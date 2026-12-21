//! Win32 handles stay owned in this module. Job membership and stdio are assigned
//! atomically at CreateProcessW, before even the suspended broker can run.

use std::ffi::OsStr;
use std::io::{self, PipeReader, pipe};
use std::mem::{size_of, size_of_val};
use std::os::windows::ffi::OsStrExt;
use std::os::windows::io::{AsRawHandle, FromRawHandle, OwnedHandle};
use std::path::Path;
use std::ptr::{null, null_mut};

use windows_sys::Win32::Foundation::{
    DUPLICATE_SAME_ACCESS, DuplicateHandle, ERROR_BROKEN_PIPE, FILETIME, HANDLE, WAIT_OBJECT_0,
    WAIT_TIMEOUT,
};
use windows_sys::Win32::System::JobObjects::{
    CreateJobObjectW, IsProcessInJob, JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
    JOBOBJECT_BASIC_ACCOUNTING_INFORMATION, JOBOBJECT_EXTENDED_LIMIT_INFORMATION,
    JobObjectBasicAccountingInformation, JobObjectExtendedLimitInformation,
    QueryInformationJobObject, SetInformationJobObject, TerminateJobObject,
};
use windows_sys::Win32::System::Pipes::PeekNamedPipe;
use windows_sys::Win32::System::Threading::{
    CREATE_NO_WINDOW, CREATE_SUSPENDED, CREATE_UNICODE_ENVIRONMENT, CreateProcessW,
    DeleteProcThreadAttributeList, EXTENDED_STARTUPINFO_PRESENT, GetCurrentProcess,
    GetExitCodeProcess, GetProcessTimes, InitializeProcThreadAttributeList,
    PROC_THREAD_ATTRIBUTE_HANDLE_LIST, PROC_THREAD_ATTRIBUTE_JOB_LIST, PROCESS_INFORMATION,
    ResumeThread, STARTF_USESTDHANDLES, STARTUPINFOEXW, STARTUPINFOW, UpdateProcThreadAttribute,
    WaitForSingleObject,
};

use crate::ProcessIdentity;

fn checked(success: i32) -> io::Result<()> {
    if success == 0 {
        return Err(io::Error::last_os_error());
    }
    Ok(())
}

fn wide(s: &OsStr) -> io::Result<Vec<u16>> {
    let mut units: Vec<u16> = s.encode_wide().collect();
    if units.contains(&0) || units.len() >= 32767 {
        return Err(io::Error::new(
            io::ErrorKind::InvalidInput,
            "Invalid Windows argument.",
        ));
    }
    units.push(0);
    Ok(units)
}

fn inherit(handle: &impl AsRawHandle) -> io::Result<OwnedHandle> {
    let mut duplicate = null_mut();
    // SAFETY: the borrowed source stays valid until duplication completes. Only the new copy is inheritable.
    unsafe {
        let this = GetCurrentProcess();
        checked(DuplicateHandle(
            this,
            handle.as_raw_handle(),
            this,
            &mut duplicate,
            0,
            1,
            DUPLICATE_SAME_ACCESS,
        ))?;
        Ok(OwnedHandle::from_raw_handle(duplicate))
    }
}

struct Attributes(Vec<usize>);

impl Drop for Attributes {
    fn drop(&mut self) {
        // SAFETY: constructed only after initialization. The allocation stays put until deletion.
        unsafe { DeleteProcThreadAttributeList(self.0.as_mut_ptr().cast()) }
    }
}

struct Job(OwnedHandle);

impl Job {
    fn new() -> io::Result<Self> {
        // SAFETY: null flags request an unnamed, non-inheritable handle. Check before taking ownership.
        let handle = unsafe { CreateJobObjectW(null(), null()) };
        if handle.is_null() {
            return Err(io::Error::last_os_error());
        }
        // SAFETY: the success handle belongs to this caller.
        let job = Self(unsafe { OwnedHandle::from_raw_handle(handle) });
        let mut limits = JOBOBJECT_EXTENDED_LIMIT_INFORMATION::default();
        limits.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
        // SAFETY: the selected information class takes exactly the supplied limits structure.
        unsafe {
            checked(SetInformationJobObject(
                job.0.as_raw_handle(),
                JobObjectExtendedLimitInformation,
                (&limits as *const JOBOBJECT_EXTENDED_LIMIT_INFORMATION).cast(),
                size_of_val(&limits) as u32,
            ))?;
        }
        Ok(job)
    }

    fn members(&self) -> io::Result<JOBOBJECT_BASIC_ACCOUNTING_INFORMATION> {
        let mut info = JOBOBJECT_BASIC_ACCOUNTING_INFORMATION::default();
        // SAFETY: the kernel writes the advertised size to a valid local result.
        unsafe {
            checked(QueryInformationJobObject(
                self.0.as_raw_handle(),
                JobObjectBasicAccountingInformation,
                (&mut info as *mut JOBOBJECT_BASIC_ACCOUNTING_INFORMATION).cast(),
                size_of_val(&info) as u32,
                null_mut(),
            ))?;
        }
        Ok(info)
    }
}

/// The broker and its descendants cannot outlive the last job handle even during unwinding.
pub(super) struct Process {
    job: Job,
    process: OwnedHandle,
    thread: OwnedHandle,
    pub identity: ProcessIdentity,
    pub stdin: Option<io::PipeWriter>,
    pub stdout: PipeReader,
    pub stderr: PipeReader,
}

impl Process {
    pub(super) fn job(&self) -> &OwnedHandle {
        &self.job.0
    }

    pub(super) fn suspended(
        binary: &Path,
        command_line: &str,
        cwd: &Path,
        environment: &[u16],
        interactive: bool,
    ) -> io::Result<Self> {
        if !environment.ends_with(&[0, 0]) {
            return Err(io::Error::new(
                io::ErrorKind::InvalidInput,
                "Invalid environment block.",
            ));
        }
        let job = Job::new()?;
        let (stdin, input) = pipe()?;
        let input = interactive.then_some(input);
        let (stdout, output) = pipe()?;
        let (stderr, errors) = pipe()?;
        let copies = [inherit(&stdin)?, inherit(&output)?, inherit(&errors)?];
        let handles = copies.each_ref().map(AsRawHandle::as_raw_handle);
        let jobs = [job.0.as_raw_handle()];
        let executable = wide(binary.as_os_str())?;
        let mut command = wide(OsStr::new(command_line))?;
        let current = wide(cwd.as_os_str())?;
        let mut result = PROCESS_INFORMATION::default();
        // SAFETY: attribute storage is pointer-aligned and sized by the API. Both backing handle
        // lists outlive the attributes and the call. All UTF-16 strings and the environment have
        // terminators, the command line is writable and each handle is explicitly whitelisted.
        let (process, thread) = unsafe {
            let mut size = 0;
            InitializeProcThreadAttributeList(null_mut(), 2, 0, &mut size);
            if size == 0 {
                return Err(io::Error::last_os_error());
            }
            let mut storage = vec![0usize; size.div_ceil(size_of::<usize>())];
            checked(InitializeProcThreadAttributeList(
                storage.as_mut_ptr().cast(),
                2,
                0,
                &mut size,
            ))?;
            let mut attributes = Attributes(storage);
            let list = attributes.0.as_mut_ptr().cast();
            for (key, data) in [
                (PROC_THREAD_ATTRIBUTE_HANDLE_LIST, handles.as_slice()),
                (PROC_THREAD_ATTRIBUTE_JOB_LIST, jobs.as_slice()),
            ] {
                checked(UpdateProcThreadAttribute(
                    list,
                    0,
                    key as usize,
                    data.as_ptr().cast(),
                    size_of_val(data),
                    null_mut(),
                    null(),
                ))?;
            }
            let start = STARTUPINFOEXW {
                StartupInfo: STARTUPINFOW {
                    cb: size_of::<STARTUPINFOEXW>() as u32,
                    dwFlags: STARTF_USESTDHANDLES,
                    hStdInput: handles[0],
                    hStdOutput: handles[1],
                    hStdError: handles[2],
                    ..Default::default()
                },
                lpAttributeList: list,
            };
            checked(CreateProcessW(
                executable.as_ptr(),
                command.as_mut_ptr(),
                null(),
                null(),
                1,
                CREATE_SUSPENDED
                    | CREATE_NO_WINDOW
                    | CREATE_UNICODE_ENVIRONMENT
                    | EXTENDED_STARTUPINFO_PRESENT,
                environment.as_ptr().cast(),
                current.as_ptr(),
                &start.StartupInfo,
                &mut result,
            ))?;
            (
                OwnedHandle::from_raw_handle(result.hProcess),
                OwnedHandle::from_raw_handle(result.hThread),
            )
        };
        let mut belongs = 0;
        let mut times = [FILETIME::default(); 4];
        let [created, exited, kernel, user] = &mut times;
        // SAFETY: all handles are owned and all output pointers refer to distinct local values.
        unsafe {
            checked(IsProcessInJob(
                process.as_raw_handle(),
                job.0.as_raw_handle(),
                &mut belongs,
            ))?;
            checked(GetProcessTimes(
                process.as_raw_handle(),
                created,
                exited,
                kernel,
                user,
            ))?;
        }
        if belongs == 0 {
            return Err(io::Error::other(
                "The suspended process was not assigned to its owner.",
            ));
        }
        let identity = ProcessIdentity {
            pid: result.dwProcessId,
            created_at_ticks: (u64::from(created.dwHighDateTime) << 32)
                | u64::from(created.dwLowDateTime),
        };
        Ok(Self {
            job,
            process,
            thread,
            identity,
            stdin: input,
            stdout,
            stderr,
        })
    }

    pub(super) fn resume(&self) -> io::Result<()> {
        // SAFETY: this is the primary thread of the process created suspended above.
        match unsafe { ResumeThread(self.thread.as_raw_handle()) } {
            1 => Ok(()),
            u32::MAX => Err(io::Error::last_os_error()),
            _ => Err(io::Error::other("Unexpected broker suspension state.")),
        }
    }

    pub(super) fn exited(&self, wait_ms: u32) -> io::Result<bool> {
        // SAFETY: the process handle stays valid through the wait.
        match unsafe { WaitForSingleObject(self.process.as_raw_handle(), wait_ms) } {
            WAIT_OBJECT_0 => Ok(true),
            WAIT_TIMEOUT => Ok(false),
            _ => Err(io::Error::last_os_error()),
        }
    }

    pub(super) fn exit_code(&self) -> io::Result<u32> {
        let mut code = 0;
        // SAFETY: the caller has confirmed exit. The code is stored in a live u32.
        unsafe { checked(GetExitCodeProcess(self.process.as_raw_handle(), &mut code))? }
        Ok(code)
    }

    pub(super) fn counts(&self) -> io::Result<(u32, u32)> {
        let counts = self.job.members()?;
        Ok((counts.ActiveProcesses, counts.TotalProcesses))
    }

    pub(super) fn stop(&self) -> io::Result<()> {
        // SAFETY: this private job refers only to this execution and its descendants.
        unsafe { checked(TerminateJobObject(self.job.0.as_raw_handle(), 125)) }
    }
}

pub(super) fn available(reader: &PipeReader) -> io::Result<usize> {
    let mut count = 0;
    let pipe: HANDLE = reader.as_raw_handle();
    // SAFETY: peek only requests the available byte count. The reader is the sole consumer.
    let result = unsafe { PeekNamedPipe(pipe, null_mut(), 0, null_mut(), &mut count, null_mut()) };
    if result == 0 {
        let error = io::Error::last_os_error();
        if error.raw_os_error() != Some(ERROR_BROKEN_PIPE as i32) {
            return Err(error);
        }
    }
    Ok(count as usize)
}
