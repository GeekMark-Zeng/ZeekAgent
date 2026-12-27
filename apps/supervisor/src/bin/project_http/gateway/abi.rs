//! Minimal external project ABI, loaded in the isolated browser helper only.
//! All owned handles remain on the initializing thread. The process handles
//! exactly one project, so extension modules are never shared across runs.
use std::{
    ffi::{CStr, c_char, c_int, c_void},
    io,
    ptr::{self, NonNull},
    sync::OnceLock,
};
use windows_sys::Win32::{
    Foundation::HMODULE,
    System::LibraryLoader::{
        GetProcAddress, LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR, LOAD_LIBRARY_SEARCH_SYSTEM32,
        LoadLibraryExW, SetDefaultDllDirectories,
    },
};

use super::invalid;

pub(super) type Raw = *mut c_void;
pub(super) type Callback = unsafe extern "C" fn(Raw, Raw) -> Raw;
#[repr(C)]
pub(super) struct Method {
    name: *const c_char,
    function: Callback,
    flags: c_int,
    doc: *const c_char,
}
// SAFETY: one immutable metadata record with only a static name and callback.
unsafe impl Sync for Method {}
static WRITE: Method = Method {
    name: c"write".as_ptr(),
    function: super::write,
    flags: 0x08, // METH_O, one borrowed positional argument
    doc: ptr::null(),
};

fn symbol(module: HMODULE, name: &CStr) -> io::Result<unsafe extern "system" fn() -> isize> {
    // SAFETY: module is held for the life of this worker and the name is terminated.
    unsafe { GetProcAddress(module, name.as_ptr().cast()) }.ok_or_else(invalid)
}

macro_rules! exports {
    ($($field:ident: $name:ident($($arg:ty),*) -> $result:ty),+$(,)?) => {
        pub(super) struct Api {
            $(pub(super) $field: unsafe extern "C" fn($($arg),*) -> $result,)+
        }
        impl Api {
            fn resolve(module: HMODULE) -> io::Result<Self> {
                Ok(Self {
                    $($field: {
                        let name = CStr::from_bytes_with_nul(concat!(stringify!($name), "\0").as_bytes())
                            .map_err(|_| invalid())?;
                        let raw = symbol(module,name)?;
                        // SAFETY: signatures below match the external C API on the
                        // supported x64 installations. A missing export fails closed.
                        unsafe { std::mem::transmute::<
                            unsafe extern "system" fn() -> isize,
                            unsafe extern "C" fn($($arg),*) -> $result
                        >(raw) }
                    },)+
                })
            }
        }
    };
}
exports! {
    set_program: Py_SetProgramName(*const u16) -> (),
    set_home: Py_SetPythonHome(*const u16) -> (),
    init: Py_InitializeEx(c_int) -> (),
    finish: Py_FinalizeEx() -> c_int,
    add_ref: Py_IncRef(Raw) -> (),
    release: Py_DecRef(Raw) -> (),
    load: PyImport_ImportModule(*const c_char) -> Raw,
    attr: PyObject_GetAttrString(Raw,*const c_char) -> Raw,
    set: PyObject_SetAttrString(Raw,*const c_char,Raw) -> c_int,
    item: PyObject_GetItem(Raw,Raw) -> Raw,
    call: PyObject_CallObject(Raw,Raw) -> Raw,
    truth: PyObject_IsTrue(Raw) -> c_int,
    tuple: PyTuple_New(isize) -> Raw,
    put: PyTuple_SetItem(Raw,isize,Raw) -> c_int,
    string: PyUnicode_FromStringAndSize(*const c_char,isize) -> Raw,
    bytes: PyBytes_FromStringAndSize(*const c_char,isize) -> Raw,
    borrow: PyBytes_AsStringAndSize(Raw,*mut *mut u8,*mut isize) -> c_int,
    boolean: PyBool_FromLong(i32) -> Raw,
    length: PyLong_FromSsize_t(isize) -> Raw,
    dictionary: PyDict_New() -> Raw,
    insert: PyDict_SetItemString(Raw,*const c_char,Raw) -> c_int,
    list: PyList_New(isize) -> Raw,
    append: PyList_Append(Raw,Raw) -> c_int,
    function: PyCFunction_NewEx(*const Method,Raw,Raw) -> Raw,
    exception: PyErr_NewException(*const c_char,Raw,Raw) -> Raw,
    raise: PyErr_SetString(Raw,*const c_char) -> (),
    clear: PyErr_Clear() -> (),
}

pub(super) static API: OnceLock<Api> = OnceLock::new();
fn api() -> &'static Api {
    API.get().expect("initialized project runtime")
}

fn wide(value: &str) -> Vec<u16> {
    value.encode_utf16().chain([0]).collect()
}

pub(super) struct Runtime {
    _home: Vec<u16>,
    _program: Vec<u16>,
}

impl Runtime {
    pub fn start(version: &str) -> io::Result<Self> {
        if !matches!(version, "311" | "312" | "313" | "314") || API.get().is_some() {
            return Err(invalid());
        }
        let root = format!(r"C:\Python{version}");
        let dll = wide(&format!(r"{root}\python{version}.dll"));
        let program = wide(&format!(r"{root}\python.exe"));
        let home = wide(&root);
        // SAFETY: the caller already verified the worker role. The sandbox
        // pinned this exact installation and DLL. Never search CWD or PATH.
        let handle = unsafe {
            if SetDefaultDllDirectories(LOAD_LIBRARY_SEARCH_SYSTEM32) == 0 {
                return Err(invalid());
            }
            LoadLibraryExW(
                dll.as_ptr(),
                ptr::null_mut(),
                LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR | LOAD_LIBRARY_SEARCH_SYSTEM32,
            )
        };
        if handle.is_null() {
            return Err(invalid());
        }
        // Leave the library mapped until process exit. User extensions can
        // register teardown hooks even after all owned objects have gone away.
        let runtime = Api::resolve(handle)?;
        for name in [
            c"Py_IsolatedFlag",
            c"Py_IgnoreEnvironmentFlag",
            c"Py_NoSiteFlag",
            c"Py_NoUserSiteDirectory",
            c"Py_DontWriteBytecodeFlag",
            c"Py_UnbufferedStdioFlag",
        ] {
            let address = symbol(handle, name)?;
            // SAFETY: each data export above is a writable C int. Only this
            // startup thread can access these flags before initialization.
            unsafe {
                (address as *mut c_int).write(1);
            }
        }
        API.set(runtime).map_err(|_| invalid())?;
        // SAFETY: NUL-terminated buffers stay alive through finalization,
        // executed once on this thread without installing signal handlers.
        unsafe {
            (api().set_program)(program.as_ptr());
            (api().set_home)(home.as_ptr());
            (api().init)(0);
        }
        Ok(Self {
            _home: home,
            _program: program,
        })
    }
}

impl Drop for Runtime {
    fn drop(&mut self) {
        // SAFETY: the application and all owned object references drop first.
        unsafe {
            (api().clear)();
            (api().finish)();
        }
    }
}

pub(super) struct Object(NonNull<c_void>);

fn ok(value: c_int) -> io::Result<()> {
    if value == 0 { Ok(()) } else { Err(invalid()) }
}

impl Object {
    fn own(raw: Raw) -> io::Result<Self> {
        NonNull::new(raw).map(Self).ok_or_else(invalid)
    }
    pub fn raw(&self) -> Raw {
        self.0.as_ptr()
    }

    pub fn module(name: &CStr) -> io::Result<Self> {
        // SAFETY: import returns an owned reference or a null error.
        Self::own(unsafe { (api().load)(name.as_ptr()) })
    }
    pub fn attr(&self, name: &CStr) -> io::Result<Self> {
        // SAFETY: the receiver outlives this call and the name is terminated.
        Self::own(unsafe { (api().attr)(self.raw(), name.as_ptr()) })
    }
    pub fn set(&self, name: &CStr, value: &Self) -> io::Result<()> {
        // SAFETY: both objects are borrowed for the duration of the call.
        ok(unsafe { (api().set)(self.raw(), name.as_ptr(), value.raw()) })
    }
    pub fn item(&self, key: &Self) -> io::Result<Self> {
        // SAFETY: borrowed container and key yield an owned item reference.
        Self::own(unsafe { (api().item)(self.raw(), key.raw()) })
    }
    pub fn truth(&self) -> io::Result<bool> {
        // SAFETY: the receiver holds an owned reference.
        match unsafe { (api().truth)(self.raw()) } {
            0 => Ok(false),
            1 => Ok(true),
            _ => Err(invalid()),
        }
    }
    pub fn call(&self, args: &[&Self]) -> io::Result<Self> {
        // SAFETY: a new private tuple consumes one extra reference per slot.
        // No partially initialized tuple is exposed to an application.
        unsafe {
            let tuple = Self::own((api().tuple)(args.len() as isize))?;
            for (index, obj) in args.iter().enumerate() {
                (api().add_ref)(obj.raw());
                ok((api().put)(tuple.raw(), index as isize, obj.raw()))?;
            }
            Self::own((api().call)(self.raw(), tuple.raw()))
        }
    }
    pub fn text(value: &str) -> io::Result<Self> {
        // SAFETY: the caller supplies valid UTF-8 for the exact stated length.
        Self::own(unsafe { (api().string)(value.as_ptr().cast(), value.len() as isize) })
    }
    pub fn bytes(value: &[u8]) -> io::Result<Self> {
        // SAFETY: this copies the exact borrowed buffer into an owned object.
        Self::own(unsafe { (api().bytes)(value.as_ptr().cast(), value.len() as isize) })
    }
    pub fn flag(value: bool) -> io::Result<Self> {
        // SAFETY: returns a new reference to the chosen boolean.
        Self::own(unsafe { (api().boolean)(i32::from(value)) })
    }
    pub fn dictionary() -> io::Result<Self> {
        // SAFETY: construct an empty owned dictionary.
        Self::own(unsafe { (api().dictionary)() })
    }
    pub fn insert(&self, key: &CStr, value: &Self) -> io::Result<()> {
        // SAFETY: only used for the CGI dictionary. The API retains the item.
        ok(unsafe { (api().insert)(self.raw(), key.as_ptr(), value.raw()) })
    }
    pub fn imports(paths: &[&str]) -> io::Result<Self> {
        // SAFETY: the list remains owned here. Append retains each supplied string.
        unsafe {
            let list = Self::own((api().list)(0))?;
            for path in paths {
                ok((api().append)(list.raw(), Self::text(path)?.raw()))?;
            }
            Ok(list)
        }
    }
    pub fn response_error() -> io::Result<Self> {
        // SAFETY: a fresh exception type also serves as the unshared identity
        // of this one response. The base and dict defaults are both null.
        Self::own(unsafe {
            (api().exception)(
                c"project.ResponseError".as_ptr(),
                ptr::null_mut(),
                ptr::null_mut(),
            )
        })
    }
    pub fn writer(error: &Self) -> io::Result<Self> {
        // SAFETY: the method record is static. Its bound error class is
        // retained for the duration of the callable.
        Self::own(unsafe { (api().function)(&WRITE, error.raw(), ptr::null_mut()) })
    }
}

impl Drop for Object {
    fn drop(&mut self) {
        // SAFETY: one release for each owned reference, always on this thread.
        unsafe { (api().release)(self.raw()) }
    }
}
