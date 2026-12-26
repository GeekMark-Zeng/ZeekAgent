//! Execute one unprivileged command. Neither tool stdout nor its exit code
//! can submit a snapshot. The guard owns a separate control stream.
use super::*;
use std::collections::BTreeSet;

#[derive(Clone, Copy)]
pub struct CommandLimits {
    pub timeout: Duration,
    pub max_output: usize,
    pub max_bytes: u64,
    pub max_files: usize,
    pub max_file_bytes: u64,
}

impl CommandLimits {
    pub fn validate(&self, plan: &Plan, inputs: &Inputs) -> Result<()> {
        plan.validate()?;
        inputs.validate(&plan.settings, &plan.cwd)?;
        if !plan.identity.command()
            || self.timeout.is_zero()
            || self.timeout > Duration::from_secs(3600)
            || !(1..=64 * 1024 * 1024).contains(&self.max_output)
            || !(1..=plan.settings.copy_limit().min(256 * 1024 * 1024)).contains(&self.max_bytes)
            || !(1..=100_000).contains(&self.max_files)
            || !(1..=64 * 1024 * 1024).contains(&self.max_file_bytes)
        {
            return Err(Error::Definition);
        }
        Ok(())
    }
}

#[derive(Serialize, Debug, Clone, Copy, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum ExitReason {
    Completed,
    Cancelled,
    Timeout,
    OutputLimit,
}

pub struct CommandExit {
    pub reason: ExitReason,
    pub code: i32,
    pub stdout: Vec<u8>,
    pub stderr: Vec<u8>,
    pub workspace: Option<WorkspaceOutput>,
}

impl CommandExit {
    fn stopped(reason: ExitReason, code: i32) -> Self {
        Self {
            reason,
            code,
            stdout: vec![],
            stderr: vec![],
            workspace: None,
        }
    }
}

#[derive(Default)]
pub struct WorkspaceOutput {
    pub files: Vec<(String, Vec<u8>)>,
    pub directories: Vec<String>,
}

fn path(field: &Value, known: &mut BTreeSet<String>) -> Result<String> {
    let bytes = field
        .as_str()
        .filter(|s| s.len() <= 8192)
        .ok_or(Error::Protocol)?;
    let text = String::from_utf8(hex::decode(bytes).map_err(|_| Error::Protocol)?)
        .map_err(|_| Error::Protocol)?;
    if text.contains(['\\', ':', '\0'])
        || text.split('/').any(|p| {
            matches!(p, "" | "." | "..")
                || p.eq_ignore_ascii_case(".git")
                || p.eq_ignore_ascii_case(".zeek")
        })
        || !known.insert(text.to_lowercase())
    {
        return Err(Error::Authority);
    }
    Ok(text)
}

async fn collect(
    mut control: Stream,
    limits: CommandLimits,
    access: &dyn Access,
) -> Result<WorkspaceOutput> {
    let mut output = WorkspaceOutput::default();
    let mut known = BTreeSet::new();
    let mut remaining = limits.max_bytes;
    let mut checked = tokio::time::Instant::now();
    access.check().await?;
    control.control("EXPORT").await?;
    loop {
        let item = control.read().await?;
        let fields = item.as_object().ok_or(Error::Protocol)?.len();
        if fields == 1 && item["complete"] == true {
            access.check().await?;
            return Ok(output);
        }
        if checked.elapsed() >= Duration::from_millis(250) {
            access.check().await?;
            checked = tokio::time::Instant::now();
        }
        if fields == 1 && item["directory"].is_string() {
            if output.directories.len() == 100_000 {
                return Err(Error::Limit);
            }
            output
                .directories
                .push(path(&item["directory"], &mut known)?);
        } else if fields == 2 && item["file"].is_string() {
            let file = path(&item["file"], &mut known)?;
            let size = item["size"].as_u64().ok_or(Error::Protocol)?;
            if size > limits.max_file_bytes || output.files.len() == limits.max_files {
                return Err(Error::Limit);
            }
            remaining = remaining.checked_sub(size).ok_or(Error::Limit)?;
            let mut bytes = Vec::with_capacity(size as usize);
            while bytes.len() < size as usize {
                if checked.elapsed() >= Duration::from_millis(250) {
                    access.check().await?;
                    checked = tokio::time::Instant::now();
                }
                control.control("NEXT").await?;
                let item = control.read().await?;
                let n = (size as usize - bytes.len()).min(30 * 1024);
                let data = item["bytes"]
                    .as_str()
                    .filter(|s| s.len() == 2 * n && item.as_object().is_some_and(|v| v.len() == 1))
                    .ok_or(Error::Protocol)?;
                let start = bytes.len();
                bytes.resize(start + n, 0);
                hex::decode_to_slice(data, &mut bytes[start..]).map_err(|_| Error::Protocol)?;
            }
            output.files.push((file, bytes));
        } else {
            return Err(Error::Protocol);
        }
        control.control("NEXT").await?;
    }
}

impl Engine {
    async fn exit_code(&self, exec: &str, id: &str, access: &dyn Access) -> Result<i32> {
        loop {
            access.check().await?;
            let state = self
                .request("GET", &format!("/exec/{exec}/json"), None, 200)
                .await?;
            if state["ID"] != exec || state["ContainerID"] != id {
                return Err(Error::Authority);
            }
            match state["Running"].as_bool() {
                Some(true) => tokio::time::sleep(Duration::from_millis(20)).await,
                Some(false) => {
                    return state["ExitCode"]
                        .as_i64()
                        .and_then(|code| i32::try_from(code).ok())
                        .filter(|v| (0..=255).contains(v))
                        .ok_or(Error::Protocol);
                }
                None => return Err(Error::Protocol),
            }
        }
    }

    async fn run(
        &self,
        plan: Plan,
        inputs: Inputs,
        limits: CommandLimits,
        access: Arc<dyn Access>,
        cleanup: &mut Cleanup,
    ) -> Result<CommandExit> {
        let Started {
            mut tool,
            control,
            container_id,
            exec_id,
        } = self
            .spawn(
                &plan,
                &inputs,
                Zeroizing::new(vec![]),
                access.as_ref(),
                cleanup,
            )
            .await?;
        let work = async {
            let streams = tool.output(limits.max_output).await?;
            let code = self
                .exit_code(&exec_id, &container_id, access.as_ref())
                .await?;
            Ok((streams, code))
        };
        let (control, ((stdout, stderr), code)) =
            supervisor::supervise(control, plan.settings, plan.targets, access.clone(), work)
                .await?;
        let workspace = collect(control, limits, access.as_ref()).await?;
        Ok(CommandExit {
            reason: ExitReason::Completed,
            code,
            stdout,
            stderr,
            workspace: Some(workspace),
        })
    }

    /// A returned receipt requires confirmed removal of this exact environment.
    /// Any ambiguous transport or cleanup failure remains unconfirmed.
    pub async fn command(
        &self,
        plan: Plan,
        inputs: Inputs,
        limits: CommandLimits,
        access: Arc<dyn Access>,
        stop: impl Future<Output = ()>,
    ) -> Result<CommandExit> {
        limits.validate(&plan, &inputs)?;
        access.check().await?;
        self.probe(&plan).await?;
        let mut cleanup = Cleanup::default();
        let result = tokio::select! {
            biased;
            _ = stop => Ok(CommandExit::stopped(ExitReason::Cancelled,125)),
            _ = tokio::time::sleep(limits.timeout) => Ok(CommandExit::stopped(ExitReason::Timeout,124)),
            value = self.run(plan, inputs, limits, access, &mut cleanup) => match value {
                Err(Error::Limit) => Ok(CommandExit::stopped(ExitReason::OutputLimit,125)),
                value => value,
            }
        };
        cleanup.finish().await?;
        result
    }
}
