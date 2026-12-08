//! Durable SQLite-backed processing job state machine.
//!
//! Audio and model payloads are deliberately kept outside this database.

use anyhow::{anyhow, bail, Context, Result};
use chrono::{DateTime, Utc};
use rand::{distributions::Alphanumeric, Rng};
use rusqlite::{params, Connection, OptionalExtension, TransactionBehavior};
use serde::{Deserialize, Serialize};
use std::{
    path::{Path, PathBuf},
    sync::Mutex,
};

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum JobStatus {
    Queued,
    Running,
    Completed,
    Failed,
    Cancelled,
}

impl JobStatus {
    fn as_str(self) -> &'static str {
        match self {
            Self::Queued => "queued",
            Self::Running => "running",
            Self::Completed => "completed",
            Self::Failed => "failed",
            Self::Cancelled => "cancelled",
        }
    }

    fn parse(value: &str) -> std::result::Result<Self, String> {
        match value {
            "queued" => Ok(Self::Queued),
            "running" => Ok(Self::Running),
            "completed" => Ok(Self::Completed),
            "failed" => Ok(Self::Failed),
            "cancelled" => Ok(Self::Cancelled),
            _ => Err(format!("Unknown persisted job status: {value}")),
        }
    }
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct ProcessingJob {
    pub id: String,
    pub status: JobStatus,
    pub progress: f64,
    pub message: String,
    pub created_at: DateTime<Utc>,
    pub updated_at: DateTime<Utc>,
    pub output_path: Option<PathBuf>,
    pub error: Option<String>,
}

struct JobUpdate<'a> {
    allowed: &'a [JobStatus],
    status: Option<JobStatus>,
    progress: Option<f64>,
    message: &'a str,
    output_path: Option<PathBuf>,
    error: Option<&'a str>,
}

const JOB_SCHEMA_VERSION: i64 = 1;

pub struct JobStore {
    connection: Mutex<Connection>,
}

impl JobStore {
    /// Open a persistent SQLite database and mark jobs from a previous process
    /// as failed. Queued and running jobs are never resumed automatically.
    pub fn open(path: impl AsRef<Path>) -> Result<Self> {
        let path = path.as_ref();
        if let Some(parent) = path.parent() {
            std::fs::create_dir_all(parent).with_context(|| {
                format!("Cannot create job database directory: {}", parent.display())
            })?;
        }
        let connection = Connection::open(path)
            .with_context(|| format!("Cannot open job database: {}", path.display()))?;
        Self::initialize(connection, true)
    }

    /// Create an isolated in-memory store for tests.
    #[cfg(test)]
    pub fn in_memory() -> Result<Self> {
        Self::initialize(Connection::open_in_memory()?, false)
    }

    fn initialize(connection: Connection, persistent: bool) -> Result<Self> {
        let schema_version: i64 =
            connection.pragma_query_value(None, "user_version", |row| row.get(0))?;
        if !(0..=JOB_SCHEMA_VERSION).contains(&schema_version) {
            bail!(
                "Unsupported job database schema version: {schema_version}; supported version is {JOB_SCHEMA_VERSION}."
            );
        }
        connection.execute_batch(
            "PRAGMA foreign_keys = ON;
             CREATE TABLE IF NOT EXISTS jobs (
                 id TEXT PRIMARY KEY,
                 status TEXT NOT NULL,
                 progress REAL NOT NULL CHECK (progress >= 0.0 AND progress <= 1.0),
                 message TEXT NOT NULL,
                 created_at TEXT NOT NULL,
                 updated_at TEXT NOT NULL,
                 output_path TEXT,
                 error TEXT
             );",
        )?;
        if schema_version == 0 {
            connection.pragma_update(None, "user_version", JOB_SCHEMA_VERSION)?;
        }
        if persistent {
            connection.execute_batch("PRAGMA journal_mode = WAL; PRAGMA synchronous = NORMAL;")?;
        }
        let now = Utc::now().to_rfc3339();
        connection.execute(
            "UPDATE jobs
             SET status = 'failed',
                 message = 'Interrupted by application shutdown',
                 error = 'The application closed before this job finished.',
                 updated_at = ?1
             WHERE status IN ('queued', 'running')",
            [now],
        )?;
        Ok(Self {
            connection: Mutex::new(connection),
        })
    }

    pub fn create(&self, message: &str) -> Result<ProcessingJob> {
        let now = Utc::now();
        let id: String = rand::thread_rng()
            .sample_iter(&Alphanumeric)
            .take(32)
            .map(char::from)
            .collect();
        let job = ProcessingJob {
            id,
            status: JobStatus::Queued,
            progress: 0.0,
            message: message.to_owned(),
            created_at: now,
            updated_at: now,
            output_path: None,
            error: None,
        };
        let connection = self.lock()?;
        connection.execute(
            "INSERT INTO jobs
             (id, status, progress, message, created_at, updated_at, output_path, error)
             VALUES (?1, ?2, ?3, ?4, ?5, ?6, NULL, NULL)",
            params![
                job.id,
                job.status.as_str(),
                job.progress,
                job.message,
                job.created_at.to_rfc3339(),
                job.updated_at.to_rfc3339()
            ],
        )?;
        Ok(job)
    }

    pub fn get(&self, id: &str) -> Result<Option<ProcessingJob>> {
        let connection = self.lock()?;
        get_from(&connection, id)
    }

    pub fn list(&self) -> Result<Vec<ProcessingJob>> {
        let connection = self.lock()?;
        let mut statement = connection.prepare(
            "SELECT id, status, progress, message, created_at, updated_at, output_path, error
             FROM jobs ORDER BY created_at ASC, id ASC",
        )?;
        let rows = statement.query_map([], row_to_job)?;
        rows.collect::<rusqlite::Result<Vec<_>>>()
            .context("Cannot read processing job history")
    }

    pub fn mark_running(&self, id: &str, message: &str) -> Result<ProcessingJob> {
        self.replace(
            id,
            JobUpdate {
                allowed: &[JobStatus::Queued],
                status: Some(JobStatus::Running),
                progress: None,
                message,
                output_path: None,
                error: None,
            },
        )
    }

    pub fn update_progress(&self, id: &str, progress: f64, message: &str) -> Result<ProcessingJob> {
        if !progress.is_finite() || !(0.0..=1.0).contains(&progress) {
            bail!("Job progress must be between 0.0 and 1.0.");
        }
        self.replace(
            id,
            JobUpdate {
                allowed: &[JobStatus::Running],
                status: None,
                progress: Some(progress),
                message,
                output_path: None,
                error: None,
            },
        )
    }

    pub fn complete(&self, id: &str, output_path: impl AsRef<Path>) -> Result<ProcessingJob> {
        let output_path = output_path
            .as_ref()
            .canonicalize()
            .context("Completed job output file does not exist")?;
        let metadata = std::fs::metadata(&output_path)?;
        if !metadata.is_file() || metadata.len() == 0 {
            bail!("A completed job must reference an existing, non-empty output file.");
        }
        self.replace(
            id,
            JobUpdate {
                allowed: &[JobStatus::Running],
                status: Some(JobStatus::Completed),
                progress: Some(1.0),
                message: "Completed",
                output_path: Some(output_path),
                error: None,
            },
        )
    }

    pub fn fail(&self, id: &str, error: &str) -> Result<ProcessingJob> {
        if error.trim().is_empty() {
            bail!("A failed job must include an error message.");
        }
        self.replace(
            id,
            JobUpdate {
                allowed: &[JobStatus::Queued, JobStatus::Running],
                status: Some(JobStatus::Failed),
                progress: None,
                message: "Failed",
                output_path: None,
                error: Some(error),
            },
        )
    }

    pub fn cancel(&self, id: &str) -> Result<ProcessingJob> {
        self.replace(
            id,
            JobUpdate {
                allowed: &[JobStatus::Queued],
                status: Some(JobStatus::Cancelled),
                progress: None,
                message: "Cancelled before processing started",
                output_path: None,
                error: None,
            },
        )
    }

    /// Mark a running job cancelled after its worker has accepted a kill signal.
    pub fn cancel_running(&self, id: &str) -> Result<ProcessingJob> {
        self.replace(
            id,
            JobUpdate {
                allowed: &[JobStatus::Running],
                status: Some(JobStatus::Cancelled),
                progress: None,
                message: "Cancellation requested; stopping inference process",
                output_path: None,
                error: None,
            },
        )
    }

    fn replace(&self, id: &str, changes: JobUpdate<'_>) -> Result<ProcessingJob> {
        let mut connection = self.lock()?;
        let transaction = connection.transaction_with_behavior(TransactionBehavior::Immediate)?;
        let mut job =
            get_from(&transaction, id)?.ok_or_else(|| anyhow!("Unknown processing job: {id}"))?;
        if !changes.allowed.contains(&job.status) {
            bail!("Cannot update a {} job.", job.status.as_str());
        }
        if let Some(status) = changes.status {
            job.status = status;
        }
        if let Some(progress) = changes.progress {
            job.progress = progress;
        }
        job.message = changes.message.to_owned();
        job.updated_at = Utc::now();
        if let Some(output_path) = changes.output_path {
            job.output_path = Some(output_path);
        }
        if let Some(error) = changes.error {
            job.error = Some(error.to_owned());
        }
        transaction.execute(
            "UPDATE jobs SET status = ?1, progress = ?2, message = ?3,
             updated_at = ?4, output_path = ?5, error = ?6 WHERE id = ?7",
            params![
                job.status.as_str(),
                job.progress,
                job.message,
                job.updated_at.to_rfc3339(),
                job.output_path
                    .as_ref()
                    .map(|path| path.to_string_lossy().into_owned()),
                job.error,
                job.id
            ],
        )?;
        transaction.commit()?;
        Ok(job)
    }

    fn lock(&self) -> Result<std::sync::MutexGuard<'_, Connection>> {
        self.connection
            .lock()
            .map_err(|_| anyhow!("Job database lock was poisoned"))
    }
}

fn get_from(connection: &Connection, id: &str) -> Result<Option<ProcessingJob>> {
    connection
        .query_row(
            "SELECT id, status, progress, message, created_at, updated_at, output_path, error
             FROM jobs WHERE id = ?1",
            [id],
            row_to_job,
        )
        .optional()
        .context("Cannot load processing job")
}

fn row_to_job(row: &rusqlite::Row<'_>) -> rusqlite::Result<ProcessingJob> {
    let status: String = row.get(1)?;
    let created_at: String = row.get(4)?;
    let updated_at: String = row.get(5)?;
    let output_path: Option<String> = row.get(6)?;
    let parse_time = |value: String| {
        DateTime::parse_from_rfc3339(&value)
            .map(|time| time.with_timezone(&Utc))
            .map_err(|error| {
                rusqlite::Error::FromSqlConversionFailure(
                    value.len(),
                    rusqlite::types::Type::Text,
                    Box::new(error),
                )
            })
    };
    let status = JobStatus::parse(&status).map_err(|error| {
        rusqlite::Error::FromSqlConversionFailure(
            status.len(),
            rusqlite::types::Type::Text,
            Box::new(std::io::Error::new(std::io::ErrorKind::InvalidData, error)),
        )
    })?;
    Ok(ProcessingJob {
        id: row.get(0)?,
        status,
        progress: row.get(2)?,
        message: row.get(3)?,
        created_at: parse_time(created_at)?,
        updated_at: parse_time(updated_at)?,
        output_path: output_path.map(PathBuf::from),
        error: row.get(7)?,
    })
}

#[cfg(test)]
mod tests {
    use super::{JobStatus, JobStore};
    use rusqlite::Connection;
    use std::fs;
    use tempfile::tempdir;

    #[test]
    fn persists_valid_job_transitions_and_history() {
        let directory = tempdir().unwrap();
        let database = directory.path().join("data/jobs.sqlite3");
        let output = directory.path().join("cover.wav");
        fs::write(&output, b"audio").unwrap();

        let store = JobStore::open(&database).unwrap();
        let queued = store.create("Waiting to start").unwrap();
        assert_eq!(queued.status, JobStatus::Queued);
        assert_eq!(
            store.mark_running(&queued.id, "Starting").unwrap().status,
            JobStatus::Running
        );
        assert_eq!(
            store
                .update_progress(&queued.id, 0.45, "Separating vocals")
                .unwrap()
                .progress,
            0.45
        );
        let completed = store.complete(&queued.id, &output).unwrap();
        assert_eq!(completed.status, JobStatus::Completed);
        drop(store);

        let reopened = JobStore::open(&database).unwrap();
        assert_eq!(reopened.get(&queued.id).unwrap(), Some(completed.clone()));
        assert_eq!(reopened.list().unwrap(), vec![completed]);
    }

    #[test]
    fn rejects_invalid_progress_and_terminal_transitions() {
        let store = JobStore::in_memory().unwrap();
        let queued = store.create("Queued").unwrap();
        assert!(store
            .update_progress(&queued.id, f64::NAN, "Invalid")
            .is_err());
        assert!(store.update_progress(&queued.id, 1.1, "Invalid").is_err());
        let cancelled = store.cancel(&queued.id).unwrap();
        assert_eq!(cancelled.status, JobStatus::Cancelled);
        assert!(store.mark_running(&queued.id, "Too late").is_err());
    }

    #[test]
    fn cancels_running_jobs_and_rejects_late_completion() {
        let store = JobStore::in_memory().unwrap();
        let job = store.create("Queued").unwrap();
        store.mark_running(&job.id, "Inference started").unwrap();

        let cancelled = store.cancel_running(&job.id).unwrap();
        assert_eq!(cancelled.status, JobStatus::Cancelled);
        assert_eq!(
            cancelled.message,
            "Cancellation requested; stopping inference process"
        );
        assert!(store.cancel_running(&job.id).is_err());
        assert!(store.update_progress(&job.id, 0.5, "Too late").is_err());
    }

    #[test]
    fn records_failures_and_rejects_empty_errors() {
        let store = JobStore::in_memory().unwrap();
        let job = store.create("Queued").unwrap();
        assert!(store.fail(&job.id, " ").is_err());
        let failed = store.fail(&job.id, "RVC failed").unwrap();
        assert_eq!(failed.status, JobStatus::Failed);
        assert_eq!(failed.error.as_deref(), Some("RVC failed"));
    }

    #[test]
    fn startup_marks_queued_and_running_jobs_as_interrupted() {
        let directory = tempdir().unwrap();
        let database = directory.path().join("jobs.sqlite3");
        let store = JobStore::open(&database).unwrap();
        let queued = store.create("Queued").unwrap();
        let running = store.create("Running").unwrap();
        store.mark_running(&running.id, "Starting").unwrap();
        drop(store);

        let reopened = JobStore::open(&database).unwrap();
        for id in [&queued.id, &running.id] {
            let restored = reopened.get(id).unwrap().unwrap();
            assert_eq!(restored.status, JobStatus::Failed);
            assert_eq!(
                restored.error.as_deref(),
                Some("The application closed before this job finished.")
            );
        }
    }

    #[test]
    fn initializes_legacy_database_schema_and_rejects_newer_versions() {
        let directory = tempdir().unwrap();
        let database = directory.path().join("legacy.sqlite3");
        let store = JobStore::open(&database).unwrap();
        drop(store);
        let connection = Connection::open(&database).unwrap();
        let version: i64 = connection
            .pragma_query_value(None, "user_version", |row| row.get(0))
            .unwrap();
        assert_eq!(version, 1);
        drop(connection);

        let newer = directory.path().join("newer.sqlite3");
        let connection = Connection::open(&newer).unwrap();
        connection.pragma_update(None, "user_version", 99).unwrap();
        drop(connection);
        assert!(JobStore::open(&newer).is_err());
    }

    #[test]
    fn completed_job_requires_non_empty_output() {
        let directory = tempdir().unwrap();
        let empty = directory.path().join("empty.wav");
        fs::write(&empty, b"").unwrap();
        let store = JobStore::in_memory().unwrap();
        let job = store.create("Queued").unwrap();
        store.mark_running(&job.id, "Starting").unwrap();
        assert!(store.complete(&job.id, &empty).is_err());
    }
}
