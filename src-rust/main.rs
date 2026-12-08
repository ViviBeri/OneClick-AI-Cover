mod jobs;

use anyhow::{bail, Context, Result};
use axum::{
    extract::{DefaultBodyLimit, Multipart, Path as AxumPath, State},
    http::{header, HeaderMap, StatusCode},
    response::{IntoResponse, Response},
    routing::{get, post},
    Json, Router,
};
use jobs::JobStore;
use oneclick_cover_core::{contracts::VoiceProfileMode, voice_store::VoiceProfileStore};
use rand::{distributions::Alphanumeric, Rng};
use serde::{Deserialize, Serialize};
use std::{
    collections::HashMap,
    env,
    net::SocketAddr,
    path::{Path, PathBuf},
    process::Stdio,
    sync::{Arc, Mutex},
};
use tokio::{
    fs,
    io::{AsyncBufReadExt, AsyncReadExt, BufReader},
    process::Command,
    sync::oneshot,
};
use tower_http::limit::RequestBodyLimitLayer;

const MAX_UPLOAD_BYTES: usize = 512 * 1024 * 1024;

#[derive(Clone)]
struct AppState {
    token: Arc<String>,
    root: PathBuf,
    jobs: Arc<JobStore>,
    voice_profiles: Arc<VoiceProfileStore>,
    cancellations: Arc<Mutex<HashMap<String, oneshot::Sender<()>>>>,
}

#[derive(Serialize)]
struct Health {
    status: &'static str,
    application: &'static str,
    inference_bridge: &'static str,
}

#[derive(Serialize)]
struct CoverResponse {
    status: &'static str,
    message: String,
    output: Option<String>,
    job_id: String,
}

#[derive(Deserialize)]
struct ProgressRequest {
    progress: f64,
    message: String,
}

#[tokio::main]
async fn main() -> Result<()> {
    let root = env::current_dir().context("Cannot resolve application directory")?;
    let host = env::var("ONECLICK_HOST").unwrap_or_else(|_| "127.0.0.1".into());
    if host != "127.0.0.1" && host != "::1" && host != "localhost" {
        bail!("The application API may only bind to loopback.");
    }

    let port: u16 = env::var("ONECLICK_PORT")
        .unwrap_or_else(|_| "8765".into())
        .parse()
        .context("ONECLICK_PORT must be a valid TCP port")?;
    let token = env::var("ONECLICK_API_TOKEN").unwrap_or_else(|_| {
        rand::thread_rng()
            .sample_iter(&Alphanumeric)
            .take(48)
            .map(char::from)
            .collect()
    });
    if token.len() < 32 {
        bail!("ONECLICK_API_TOKEN must contain at least 32 characters.");
    }

    for dir in ["uploads", "models/voices", "outputs", "logs", "data"] {
        fs::create_dir_all(root.join(dir)).await?;
    }

    let jobs = Arc::new(JobStore::open(root.join("data/jobs.sqlite3"))?);
    let voice_profiles = Arc::new(VoiceProfileStore::open(
        root.join("data/voice_profiles.sqlite3"),
    )?);
    let state = AppState {
        token: Arc::new(token),
        root,
        jobs,
        voice_profiles,
        cancellations: Arc::new(Mutex::new(HashMap::new())),
    };
    let app = Router::new()
        .route("/health", get(health))
        .route("/jobs", post(create_job).get(list_jobs))
        .route("/jobs/:id", get(get_job).delete(cancel_job))
        .route("/jobs/:id/progress", post(update_job_progress))
        .layer(DefaultBodyLimit::max(MAX_UPLOAD_BYTES))
        .layer(RequestBodyLimitLayer::new(MAX_UPLOAD_BYTES))
        .with_state(state);

    let address: SocketAddr = format!("{host}:{port}").parse()?;
    let listener = tokio::net::TcpListener::bind(address).await?;
    println!("OneClick AI Cover Rust service listening on http://{address}");
    axum::serve(listener, app).await?;
    Ok(())
}

fn authenticate(state: &AppState, headers: &HeaderMap) -> Result<(), Response> {
    let supplied = headers
        .get(header::AUTHORIZATION)
        .and_then(|value| value.to_str().ok())
        .unwrap_or("");
    let expected = format!("Bearer {}", state.token.as_str());
    if supplied.as_bytes() != expected.as_bytes() {
        return Err((StatusCode::UNAUTHORIZED, "Authentication required").into_response());
    }
    Ok(())
}

async fn health(State(state): State<AppState>, headers: HeaderMap) -> Response {
    if let Err(response) = authenticate(&state, &headers) {
        return response;
    }
    Json(Health {
        status: "ok",
        application: "oneclick-ai-cover",
        inference_bridge: "python-compatibility",
    })
    .into_response()
}

async fn list_jobs(State(state): State<AppState>, headers: HeaderMap) -> Response {
    if let Err(response) = authenticate(&state, &headers) {
        return response;
    }
    match state.jobs.list() {
        Ok(jobs) => Json(jobs).into_response(),
        Err(error) => (
            StatusCode::INTERNAL_SERVER_ERROR,
            format!("Could not read job history: {error}"),
        )
            .into_response(),
    }
}

async fn get_job(
    State(state): State<AppState>,
    headers: HeaderMap,
    AxumPath(id): AxumPath<String>,
) -> Response {
    if let Err(response) = authenticate(&state, &headers) {
        return response;
    }
    match state.jobs.get(&id) {
        Ok(Some(job)) => Json(job).into_response(),
        Ok(None) => (StatusCode::NOT_FOUND, "Processing job was not found").into_response(),
        Err(error) => (
            StatusCode::INTERNAL_SERVER_ERROR,
            format!("Could not read processing job: {error}"),
        )
            .into_response(),
    }
}

async fn update_job_progress(
    State(state): State<AppState>,
    headers: HeaderMap,
    AxumPath(id): AxumPath<String>,
    Json(request): Json<ProgressRequest>,
) -> Response {
    if let Err(response) = authenticate(&state, &headers) {
        return response;
    }
    match state
        .jobs
        .update_progress(&id, request.progress, &request.message)
    {
        Ok(job) => Json(job).into_response(),
        Err(error) => (
            StatusCode::CONFLICT,
            format!("Could not update processing job: {error}"),
        )
            .into_response(),
    }
}

async fn cancel_job(
    State(state): State<AppState>,
    headers: HeaderMap,
    AxumPath(id): AxumPath<String>,
) -> Response {
    if let Err(response) = authenticate(&state, &headers) {
        return response;
    }
    let current = match state.jobs.get(&id) {
        Ok(Some(job)) => job,
        Ok(None) => return (StatusCode::NOT_FOUND, "Processing job was not found").into_response(),
        Err(error) => {
            return (
                StatusCode::INTERNAL_SERVER_ERROR,
                format!("Could not read processing job: {error}"),
            )
                .into_response()
        }
    };

    match current.status {
        jobs::JobStatus::Queued => match state.jobs.cancel(&id) {
            Ok(job) => Json(job).into_response(),
            Err(error) => (
                StatusCode::CONFLICT,
                format!("Could not cancel processing job: {error}"),
            )
                .into_response(),
        },
        jobs::JobStatus::Running => {
            let sender = match state.cancellations.lock() {
                Ok(mut active) => active.remove(&id),
                Err(_) => {
                    return (
                        StatusCode::INTERNAL_SERVER_ERROR,
                        "Cancellation registry is unavailable",
                    )
                        .into_response()
                }
            };
            let Some(sender) = sender else {
                return (
                    StatusCode::CONFLICT,
                    "The active inference worker cannot be reached",
                )
                    .into_response();
            };
            match state.jobs.cancel_running(&id) {
                Ok(job) => {
                    let _ = sender.send(());
                    Json(job).into_response()
                }
                Err(error) => {
                    if let Ok(mut active) = state.cancellations.lock() {
                        active.insert(id, sender);
                    }
                    (
                        StatusCode::CONFLICT,
                        format!("Could not cancel processing job: {error}"),
                    )
                        .into_response()
                }
            }
        }
        _ => (StatusCode::CONFLICT, "A terminal job cannot be cancelled").into_response(),
    }
}

async fn create_job(
    State(state): State<AppState>,
    headers: HeaderMap,
    mut multipart: Multipart,
) -> Response {
    if let Err(response) = authenticate(&state, &headers) {
        return response;
    }

    let mut song_name: Option<String> = None;
    let mut profile_id: Option<String> = None;
    let mut format = "WAV".to_string();
    let mut pitch = 0_i32;
    let mut rights_confirmed = false;
    let mut trust_confirmed = false;
    let mut song_bytes: Option<Vec<u8>> = None;

    loop {
        let field = match multipart.next_field().await {
            Ok(Some(field)) => field,
            Ok(None) => break,
            Err(_) => {
                return (StatusCode::BAD_REQUEST, "Invalid multipart request").into_response()
            }
        };
        let name = field.name().unwrap_or("").to_string();
        match name.as_str() {
            "song" => {
                let filename = field.file_name().unwrap_or("upload.wav").to_string();
                if !safe_audio_name(&filename) {
                    return (StatusCode::BAD_REQUEST, "Song must be WAV, MP3, or FLAC")
                        .into_response();
                }
                match field.bytes().await {
                    Ok(bytes) if !bytes.is_empty() => {
                        song_name = Some(filename);
                        song_bytes = Some(bytes.to_vec());
                    }
                    _ => {
                        return (StatusCode::BAD_REQUEST, "Song upload is empty or invalid")
                            .into_response()
                    }
                }
            }
            "profile_id" => profile_id = field.text().await.ok(),
            "format" => {
                if let Ok(value) = field.text().await {
                    format = value;
                }
            }
            "pitch" => {
                if let Ok(value) = field.text().await {
                    pitch = value.parse().unwrap_or(999);
                }
            }
            "rights_confirmed" => {
                rights_confirmed = field.text().await.unwrap_or_default() == "true"
            }
            "trust_confirmed" => trust_confirmed = field.text().await.unwrap_or_default() == "true",
            _ => {}
        }
    }

    if !rights_confirmed {
        return (
            StatusCode::FORBIDDEN,
            "Source audio and target voice permission is required",
        )
            .into_response();
    }
    if !trust_confirmed {
        return (
            StatusCode::FORBIDDEN,
            "Explicit voice-checkpoint trust acknowledgement is required",
        )
            .into_response();
    }
    if !(-24..=24).contains(&pitch) {
        return (StatusCode::BAD_REQUEST, "Pitch must be between -24 and +24").into_response();
    }
    if format != "WAV" && format != "MP3" {
        return (StatusCode::BAD_REQUEST, "Format must be WAV or MP3").into_response();
    }

    let Some(song_name) = song_name else {
        return (StatusCode::BAD_REQUEST, "Song upload is required").into_response();
    };
    let Some(profile_id) = profile_id else {
        return (
            StatusCode::FORBIDDEN,
            "A verified voice profile ID is required; legacy model-filename requests are disabled.",
        )
            .into_response();
    };
    let profile = match state.voice_profiles.eligible_for_conversion_with_artifacts(
        &profile_id,
        state.root.join("models/voices"),
    ) {
        Ok(profile) => profile,
        Err(error) => {
            return (
                StatusCode::FORBIDDEN,
                format!("Voice profile is not eligible for conversion: {error}"),
            )
                .into_response()
        }
    };
    if profile.mode != VoiceProfileMode::Imported {
        return (
            StatusCode::NOT_IMPLEMENTED,
            "This inference bridge currently supports imported RVC profiles only.",
        )
            .into_response();
    }
    let checkpoint_artifacts: Vec<_> = profile
        .artifacts
        .iter()
        .filter(|artifact| artifact.role == "voice_checkpoint")
        .collect();
    if checkpoint_artifacts.len() != 1 {
        return (
            StatusCode::UNPROCESSABLE_ENTITY,
            "Imported profile must reference exactly one voice_checkpoint artifact.",
        )
            .into_response();
    }
    let model_path = match oneclick_cover_core::artifacts::verify_managed_artifact(
        state.root.join("models/voices"),
        checkpoint_artifacts[0],
    ) {
        Ok(path) if path.extension().and_then(|value| value.to_str()) == Some("pth") => path,
        Ok(_) => {
            return (
                StatusCode::UNPROCESSABLE_ENTITY,
                "Imported voice checkpoint must use the .pth format.",
            )
                .into_response()
        }
        Err(error) => {
            return (
                StatusCode::FORBIDDEN,
                format!("Voice checkpoint integrity verification failed: {error}"),
            )
                .into_response()
        }
    };

    let upload_dir = state.root.join("uploads");
    let output_dir = state.root.join("outputs");
    let unique: String = rand::thread_rng()
        .sample_iter(&Alphanumeric)
        .take(12)
        .map(char::from)
        .collect();
    let song_path = upload_dir.join(format!("{unique}-{song_name}"));

    if let Some(bytes) = song_bytes {
        if let Err(error) = fs::write(&song_path, bytes).await {
            return (
                StatusCode::INTERNAL_SERVER_ERROR,
                format!("Could not save upload: {error}"),
            )
                .into_response();
        }
    }

    let bridge = state.root.join(".venv/Scripts/python.exe");
    let script = state.root.join("scripts/run_local_cover.py");
    if !bridge.is_file() || !script.is_file() {
        let _ = fs::remove_file(&song_path).await;
        return (
            StatusCode::SERVICE_UNAVAILABLE,
            "Python inference bridge is not installed.",
        )
            .into_response();
    }

    let job = match state.jobs.create("Waiting to start") {
        Ok(job) => job,
        Err(error) => {
            let _ = fs::remove_file(&song_path).await;
            return (
                StatusCode::INTERNAL_SERVER_ERROR,
                format!("Could not create processing job: {error}"),
            )
                .into_response();
        }
    };
    let job_id = job.id.clone();
    let jobs = Arc::clone(&state.jobs);
    let cancellations = Arc::clone(&state.cancellations);
    let song_path_for_worker = song_path.clone();
    let output_dir_for_worker = output_dir.clone();
    let (cancel_tx, mut cancel_rx) = oneshot::channel();
    let cancellation_registered = match cancellations.lock() {
        Ok(mut active) => {
            active.insert(job_id.clone(), cancel_tx);
            true
        }
        Err(_) => false,
    };
    if !cancellation_registered {
        let _ = state
            .jobs
            .fail(&job_id, "Cancellation registry is unavailable.");
        let _ = fs::remove_file(&song_path).await;
        return (
            StatusCode::INTERNAL_SERVER_ERROR,
            "Could not register the inference worker",
        )
            .into_response();
    }

    tokio::spawn(async move {
        if let Err(error) = jobs.mark_running(&job_id, "Starting audio inference") {
            let _ = jobs.fail(&job_id, &error.to_string());
            if let Ok(mut active) = cancellations.lock() {
                active.remove(&job_id);
            }
            let _ = fs::remove_file(&song_path_for_worker).await;
            return;
        }

        let mut command = Command::new(bridge);
        command
            .arg(script)
            .arg("--song")
            .arg(&song_path_for_worker)
            .arg("--model")
            .arg(&model_path)
            .arg("--output-dir")
            .arg(&output_dir_for_worker)
            .arg("--format")
            .arg(&format)
            .arg("--pitch")
            .arg(pitch.to_string())
            .arg("--confirm-rights")
            .arg("--trust-model")
            .env("HF_HUB_DISABLE_TELEMETRY", "1")
            .stdin(Stdio::null())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .kill_on_drop(true);

        let result = match command.spawn() {
            Ok(mut child) => {
                let stdout = child.stdout.take();
                let mut stderr = child.stderr.take();
                let progress_jobs = Arc::clone(&jobs);
                let progress_job_id = job_id.clone();
                let stdout_task = tokio::spawn(async move {
                    let mut output = String::new();
                    if let Some(stream) = stdout {
                        let mut reader = BufReader::new(stream);
                        let mut line = String::new();
                        loop {
                            line.clear();
                            match reader.read_line(&mut line).await {
                                Ok(0) | Err(_) => break,
                                Ok(_) => {
                                    if let Some((progress, message)) = parse_progress_line(&line) {
                                        let _ = progress_jobs.update_progress(
                                            &progress_job_id,
                                            progress,
                                            message,
                                        );
                                    }
                                    output.push_str(&line);
                                }
                            }
                        }
                    }
                    output.into_bytes()
                });
                let stderr_task = tokio::spawn(async move {
                    let mut bytes = Vec::new();
                    if let Some(stream) = stderr.as_mut() {
                        let _ = stream.read_to_end(&mut bytes).await;
                    }
                    bytes
                });

                let status = loop {
                    match child.try_wait() {
                        Ok(Some(status)) => break Ok(status),
                        Ok(None) => {}
                        Err(error) => break Err(error),
                    }
                    if cancel_rx.try_recv().is_ok() {
                        let _ = child.kill().await;
                        break child.wait().await;
                    }
                    tokio::time::sleep(std::time::Duration::from_millis(100)).await;
                };
                let stdout = stdout_task.await.unwrap_or_default();
                let stderr = stderr_task.await.unwrap_or_default();
                status.map(|status| (status, stdout, stderr))
            }
            Err(error) => Err(error),
        };

        match result {
            Ok((status, stdout, _stderr)) if status.success() => {
                let stdout = String::from_utf8_lossy(&stdout);
                let path = stdout
                    .lines()
                    .find_map(|line| line.strip_prefix("Cover created: "))
                    .map(str::to_string);
                match path {
                    Some(path) => {
                        if let Err(error) = jobs.complete(&job_id, &path) {
                            let _ = jobs.fail(&job_id, &error.to_string());
                        }
                    }
                    None => {
                        let _ = jobs.fail(
                            &job_id,
                            "Inference completed but did not report an output path.",
                        );
                    }
                }
            }
            Ok((status, _stdout, _stderr)) => {
                if matches!(jobs.get(&job_id), Ok(Some(job)) if job.status == jobs::JobStatus::Cancelled)
                {
                    // The cancellation request already persisted the terminal state.
                } else {
                    let message = format!("Inference process exited with status {status}.");
                    let _ = jobs.fail(&job_id, &message);
                }
            }
            Err(error) => {
                let _ = jobs.fail(&job_id, &error.to_string());
            }
        }

        if let Ok(mut active) = cancellations.lock() {
            active.remove(&job_id);
        }
        let _ = fs::remove_file(&song_path_for_worker).await;
    });

    (
        StatusCode::ACCEPTED,
        Json(CoverResponse {
            status: "queued",
            message: "Processing job accepted. Poll GET /jobs/:id for status.".into(),
            output: None,
            job_id: job.id,
        }),
    )
        .into_response()
}

fn parse_progress_line(line: &str) -> Option<(f64, &str)> {
    let value = line.trim().strip_prefix('[')?;
    let (percentage, message) = value.split_once("%]")?;
    let percentage = percentage.trim().parse::<f64>().ok()?;
    if !percentage.is_finite() || !(0.0..=100.0).contains(&percentage) {
        return None;
    }
    let message = message.trim();
    if message.is_empty() {
        return None;
    }
    Some((percentage / 100.0, message))
}

fn safe_audio_name(name: &str) -> bool {
    let path = Path::new(name);
    !name.contains('/')
        && !name.contains(char::from(92))
        && path.file_name().and_then(|value| value.to_str()) == Some(name)
        && matches!(
            path.extension()
                .and_then(|value| value.to_str())
                .unwrap_or("")
                .to_ascii_lowercase()
                .as_str(),
            "wav" | "mp3" | "flac"
        )
}

#[cfg(test)]
mod tests {
    use super::safe_audio_name;

    #[test]
    fn parses_only_valid_progress_lines() {
        assert_eq!(
            super::parse_progress_line("[ 25.0%] Separating vocals"),
            Some((0.25, "Separating vocals"))
        );
        assert_eq!(
            super::parse_progress_line("[100.0%] Mixing"),
            Some((1.0, "Mixing"))
        );
        assert!(super::parse_progress_line("ordinary log output").is_none());
        assert!(super::parse_progress_line("[120.0%] Invalid").is_none());
        assert!(super::parse_progress_line("[NaN%] Invalid").is_none());
        assert!(super::parse_progress_line("[20.0%]   ").is_none());
    }

    #[test]
    fn accepts_supported_audio_names() {
        assert!(safe_audio_name("song.wav"));
        assert!(safe_audio_name("song.MP3"));
        assert!(safe_audio_name("song.flac"));
    }

    #[test]
    fn rejects_path_traversal_and_unsupported_types() {
        assert!(!safe_audio_name("../song.wav"));
        assert!(!safe_audio_name("..\\song.wav"));
        assert!(!safe_audio_name("song.exe"));
    }
}
