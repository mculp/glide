// Only the app launches this worker. Its import paths are relative to this
// executable, even when the app is moved or launched from a read-only volume.
#include <Python.h>
#import <Foundation/Foundation.h>
#import <mach-o/dyld.h>

static BOOL appendPath(PyConfig *cfg, NSString *path) {
    wchar_t *name = Py_DecodeLocale(path.fileSystemRepresentation, NULL);
    if (name == NULL) return NO;
    PyStatus status = PyWideStringList_Append(&cfg->module_search_paths, name);
    PyMem_RawFree(name);
    return !PyStatus_Exception(status);
}

static BOOL startup(NSString *executable, int argc, char **argv) {
    NSString *contents = executable.stringByDeletingLastPathComponent.stringByDeletingLastPathComponent;
    NSString *resources = [contents stringByAppendingPathComponent:@"Resources"];
    NSString *frameworks = [contents stringByAppendingPathComponent:@"Frameworks"];
    PyPreConfig pre;
    PyPreConfig_InitIsolatedConfig(&pre);
    pre.utf8_mode = 1;
    if (PyStatus_Exception(Py_PreInitialize(&pre))) return NO;
    PyConfig c;
    PyConfig_InitIsolatedConfig(&c);
    c.parse_argv = 0;
    c.use_environment = 0;
    c.site_import = 0;
    c.user_site_directory = 0;
    c.write_bytecode = 0;
    c.buffered_stdio = 0;
    c.remote_debug = 0;
    c.module_search_paths_set = 1;
    BOOL ok = !PyStatus_Exception(PyConfig_SetBytesArgv(&c, argc, argv)) &&
        !PyStatus_Exception(PyConfig_SetBytesString(&c, &c.home, resources.fileSystemRepresentation)) &&
        !PyStatus_Exception(PyConfig_SetBytesString(&c, &c.executable, executable.fileSystemRepresentation)) &&
        !PyStatus_Exception(PyConfig_SetBytesString(&c, &c.program_name, executable.fileSystemRepresentation)) &&
        appendPath(&c, [resources stringByAppendingPathComponent:@"engine"]) &&
        appendPath(&c, [resources stringByAppendingPathComponent:@"python314.zip"]) &&
        appendPath(&c, frameworks) &&
        !PyStatus_Exception(Py_InitializeFromConfig(&c));
    PyConfig_Clear(&c);
    return ok;
}

int main(int argc, char *argv[]) {
    @autoreleasepool {
        char path[PATH_MAX], resolved[PATH_MAX];
        uint32_t length = sizeof(path);
        if (_NSGetExecutablePath(path, &length) || !realpath(path, resolved)) return 70;
        if (argc > 2 || (argc == 2 && strcmp(argv[1], "--self-test"))) return 64;
        // Use macOS's public trust bundle, not a build-machine OpenSSL path.
        setenv("SSL_CERT_FILE", "/etc/ssl/cert.pem", 1);
        unsetenv("SSL_CERT_DIR");
        if (!startup([NSString stringWithUTF8String:resolved], argc, argv)) return 70;
        PySys_SetObject("_glide_app", Py_True);
        PyObject *module = PyImport_ImportModule("bundled");
        PyObject *result = module ? PyObject_CallMethod(module, "main", NULL) : NULL;
        int code = result ? (int)PyLong_AsLong(result) : 70;
        // Never print a traceback or startup packet containing a credential.
        PyErr_Clear();
        Py_XDECREF(result);
        Py_XDECREF(module);
        return Py_FinalizeEx() < 0 ? 70 : code;
    }
}
