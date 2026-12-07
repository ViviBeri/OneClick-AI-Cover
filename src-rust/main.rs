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
use rand::{distributions::Alphanumeric, Rng};
use serde::{Deserialize, Serialize};
use std::{
    env,
    net::SocketAddr,
    path::{Path, PathBuf},
    process::Stdio,
    sync::Arc,
};
use tokio::{fs, process::Command};
use tower_http::limit::RequestBodyLimitLayer;

const MAX_UPLOAD_BYTES: usize = 512 * 1024 * 1024;

#[derive(Clone)]
struct AppState {
    token: Arc<String>,
    root: PathBuf,
    jobs: Arc<JobStore>,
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
    let state = AppState {
        token: Arc::new(token),
        root,
        jobs,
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
    match state.jobs.cancel(&id) {
        Ok(job) => Json(job).into_response(),
        Err(error) => (
            StatusCode::CONFLICT,
            format!("Could not cancel processing job: {error}"),
        )
            .into_response(),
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
    let mut model_name: Option<String> = None;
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
            "model" => model_name = field.text().await.ok(),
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
    let Some(model_name) = model_name else {
        return (StatusCode::BAD_REQUEST, "Voice model is required").into_response();
    };
    if Path::new(&model_name)
        .file_name()
        .and_then(|value| value.to_str())
        != Some(model_name.as_str())
        || !model_name.to_lowercase().ends_with(".pth")
    {
        return (
            StatusCode::BAD_REQUEST,
            "Model must be an existing .pth filename",
        )
            .into_response();
    }

    let model_dir = state.root.join("models/voices");
    let model_path = match fs::canonicalize(model_dir.join(&model_name)).await {
        Ok(path) if path.starts_with(&model_dir) && path.is_file() => path,
        _ => return (StatusCode::NOT_FOUND, "Voice model was not found").into_response(),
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
    if let Err(error) = state.jobs.mark_running(&job.id, "Starting audio inference") {
        let _ = fs::remove_file(&song_path).await;
        return (
            StatusCode::INTERNAL_SERVER_ERROR,
            format!("Could not start processing job: {error}"),
        )
            .into_response();
    }

    let output = Command::new(bridge)
        .arg(script)
        .arg("--song")
        .arg(&song_path)
        .arg("--model")
        .arg(&model_path)
        .arg("--output-dir")
        .arg(&output_dir)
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
        .output()
        .await;

    match output {
        Ok(result) if result.status.success() => {
            let stdout = String::from_utf8_lossy(&result.stdout);
            let path = stdout
                .lines()
                .find_map(|line| line.strip_prefix("Cover created: "))
                .map(str::to_string);
            match path {
                Some(path) => match state.jobs.complete(&job.id, &path) {
                    Ok(_) => Json(CoverResponse {
                        status: "completed",
                        message:
                            "Inference completed through the isolated Python compatibility bridge."
                                .into(),
                        output: Some(path),
                        job_id: job.id,
                    })
                    .into_response(),
                    Err(error) => {
                        let _ = state.jobs.fail(&job.id, &error.to_string());
                        (
                            StatusCode::UNPROCESSABLE_ENTITY,
                            format!("Inference output failed validation: {error}"),
                        )
                            .into_response()
                    }
                },
                None => {
                    let message = "Inference completed but did not report an output path.";
                    let _ = state.jobs.fail(&job.id, message);
                    (StatusCode::UNPROCESSABLE_ENTITY, message).into_response()
                }
            }
        }
        Ok(result) => {
            let diagnostic = String::from_utf8_lossy(&result.stderr);
            let tail = diagnostic
                .chars()
                .rev()
                .take(3000)
                .collect::<String>()
                .chars()
                .rev()
                .collect::<String>();
            let _ = state.jobs.fail(&job.id, &tail);
            (
                StatusCode::UNPROCESSABLE_ENTITY,
                format!("Inference failed: {tail}"),
            )
                .into_response()
        }
        Err(error) => {
            let _ = state.jobs.fail(&job.id, &error.to_string());
            (
                StatusCode::INTERNAL_SERVER_ERROR,
                format!("Could not start inference bridge: {error}"),
            )
                .into_response()
        }
    }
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
