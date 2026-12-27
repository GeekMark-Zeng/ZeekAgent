//! The project runtime supplies standard WSGI semantics. Rust constructs a
//! closed request environment and bounds the response while it is written.
mod abi;

use super::{BODY_LIMIT, Cgi, HEADER_LIMIT, invalid};
use abi::{API, Object, Raw, Runtime};
use std::{cell::RefCell, io, path::Path, ptr};

const LIMIT: usize = BODY_LIMIT + HEADER_LIMIT + 4;

struct Capture {
    identity: Raw,
    bytes: Vec<u8>,
}

thread_local! {
    static OUTPUT: RefCell<Option<Capture>> = const { RefCell::new(None) };
}

// One positional bytes argument. This callable never permits an out-of-band
// write or allocation past the per-request boundary. A project thread that
// reuses the handler after its request cannot address the active buffer.
unsafe extern "C" fn write(error: Raw, value: Raw) -> Raw {
    let Some(api) = API.get() else {
        return ptr::null_mut();
    };
    let (mut data, mut len) = (ptr::null_mut(), 0_isize);
    // SAFETY: METH_O passes a borrowed object while holding the interpreter
    // lock. The exported bytes remain valid until this function returns.
    if unsafe { (api.borrow)(value, &mut data, &mut len) } != 0 {
        return ptr::null_mut();
    }
    let accepted = OUTPUT.try_with(|buffer| {
        let mut guard = buffer.try_borrow_mut().ok()?;
        let output = &mut guard.as_mut().filter(|sink| sink.identity == error)?.bytes;
        let count = usize::try_from(len).ok()?;
        if data.is_null() || count > LIMIT - output.len() {
            *guard = None;
            return None;
        }
        // SAFETY: count is the checked length of this borrowed byte string.
        output.extend_from_slice(unsafe { std::slice::from_raw_parts(data, count) });
        Some(())
    });
    // SAFETY: the method is bound to a retained exception class. A successful
    // write returns the new reference expected by the public stream protocol.
    unsafe {
        if matches!(accepted, Ok(Some(()))) {
            (api.length)(len)
        } else {
            (api.raise)(
                error,
                c"Application exceeded its response boundary.".as_ptr(),
            );
            ptr::null_mut()
        }
    }
}

pub(super) struct Project {
    app: Object,
    handler: Object,
    bytes: Object,
    namespace: Object,
    stderr: Object,
    _runtime: Runtime,
}

impl Project {
    pub fn open(version: &str, entry: &str) -> io::Result<Self> {
        let runtime = Runtime::start(version)?;
        let sys = Object::module(c"sys")?;
        let flags = sys.attr(c"flags")?;
        for flag in [
            c"isolated",
            c"ignore_environment",
            c"no_site",
            c"no_user_site",
            c"dont_write_bytecode",
        ] {
            if !flags.attr(flag)?.truth()? {
                return Err(invalid());
            }
        }
        let root = format!(r"C:\Python{version}");
        let library = format!(r"{root}\Lib");
        let extensions = format!(r"{root}\DLLs");
        // Load standard modules before allowing any project import.
        sys.set(c"path", &Object::imports(&[&library, &extensions, &root])?)?;
        let stderr = sys.attr(c"stderr")?;
        let streams = Object::module(c"io")?;
        let empty = streams.attr(c"StringIO")?.call(&[])?;
        for key in [c"stdout", c"__stdout__"] {
            sys.set(key, &stderr)?;
        }
        for key in [c"stdin", c"__stdin__"] {
            sys.set(key, &empty)?;
        }
        let bytes = streams.attr(c"BytesIO")?;
        let handler = Object::module(c"wsgiref.handlers")?.attr(c"BaseCGIHandler")?;
        let run = Object::module(c"runpy")?.attr(c"run_path")?;
        let namespace = Object::module(c"types")?.attr(c"SimpleNamespace")?;
        let cwd = std::env::current_dir()?;
        let directory = cwd.join(Path::new(entry).parent().ok_or_else(invalid)?);
        let cwd = cwd.to_str().ok_or_else(invalid)?;
        let directory = directory.to_str().ok_or_else(invalid)?;
        sys.set(
            c"path",
            &Object::imports(&[directory, cwd, &library, &extensions, &root])?,
        )?;
        sys.set(c"argv", &Object::imports(&[entry])?)?;
        let module = run.call(&[
            &Object::text(entry)?,
            &Object::dictionary()?,
            &Object::text("__zeek_wsgi__")?,
        ])?;
        let app = module.item(&Object::text("application")?)?;
        Ok(Self {
            app,
            handler,
            bytes,
            namespace,
            stderr,
            _runtime: runtime,
        })
    }

    pub fn exchange(&mut self, request: Cgi) -> io::Result<Vec<u8>> {
        let fields = Object::dictionary()?;
        for (name, value) in request.fields {
            fields.insert(name, &Object::text(&value)?)?;
        }
        let input = self.bytes.call(&[&Object::bytes(&request.body)?])?;
        let sink = self.namespace.call(&[])?;
        let error = Object::response_error()?;
        sink.set(c"write", &Object::writer(&error)?)?;
        sink.set(c"flush", &self.stderr.attr(c"flush")?)?;
        let single = Object::flag(false)?;
        let request =
            self.handler
                .call(&[&input, &sink, &self.stderr, &fields, &single, &single])?;
        request.set(c"os_environ", &Object::dictionary()?)?;
        let run = request.attr(c"run")?;
        OUTPUT.with(|out| {
            out.replace(Some(Capture {
                identity: error.raw(),
                bytes: Vec::new(),
            }))
        });
        let result = run.call(&[&self.app]);
        let bytes = OUTPUT.with(|out| out.take()).ok_or_else(invalid)?.bytes;
        result?;
        // The handler clears this flag only after completing the response.
        // An interrupted iterator cannot turn a partial body into success.
        if request.attr(c"headers_sent")?.truth()? {
            return Err(invalid());
        }
        Ok(bytes)
    }
}
