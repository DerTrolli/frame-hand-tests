// Pictures for overlays through an OpenGL texture instead of SetOverlayFromFile (Trolli, B3-B6: every file reload
// made the card and the tab blink). EGL and GL are loaded at run time (dlopen), so the helper still starts, and falls
// back to files, where they are missing. A headless EGL context (pbuffer or surfaceless) is enough: SteamVR copies
// the texture on SetOverlayTexture. UmeFrame's settings app shows GL overlays work on the Frame.
#pragma once
#include <dlfcn.h>

#include <cstdint>
#include <cstdio>
#include <string>
#include <vector>

namespace glt {

using EGLDisplay = void*;
using EGLConfig = void*;
using EGLContext = void*;
using EGLSurface = void*;
using EGLint = int32_t;
using EGLBoolean = unsigned int;
using GLuint = unsigned int;
using GLenum = unsigned int;
using GLint = int;
using GLsizei = int;

constexpr EGLint EGL_NONE = 0x3038, EGL_SURFACE_TYPE = 0x3033, EGL_PBUFFER_BIT = 0x0001, EGL_RENDERABLE_TYPE = 0x3040,
                 EGL_OPENGL_BIT = 0x0008, EGL_WIDTH = 0x3057, EGL_HEIGHT = 0x3056, EGL_RED_SIZE = 0x3024,
                 EGL_GREEN_SIZE = 0x3023, EGL_BLUE_SIZE = 0x3022, EGL_ALPHA_SIZE = 0x3021;
constexpr unsigned EGL_OPENGL_API = 0x30A2;
constexpr GLenum GL_TEXTURE_2D = 0x0DE1, GL_RGBA = 0x1908, GL_RGBA8 = 0x8058, GL_UNSIGNED_BYTE = 0x1401,
                 GL_TEXTURE_MIN_FILTER = 0x2801, GL_TEXTURE_MAG_FILTER = 0x2800, GL_LINEAR = 0x2601,
                 GL_UNPACK_ALIGNMENT = 0x0CF5;

struct Gl {
    // EGL
    EGLDisplay (*GetDisplay)(void*) = nullptr;
    EGLBoolean (*Initialize)(EGLDisplay, EGLint*, EGLint*) = nullptr;
    EGLBoolean (*BindAPI)(unsigned) = nullptr;
    EGLBoolean (*ChooseConfig)(EGLDisplay, const EGLint*, EGLConfig*, EGLint, EGLint*) = nullptr;
    EGLSurface (*CreatePbufferSurface)(EGLDisplay, EGLConfig, const EGLint*) = nullptr;
    EGLContext (*CreateContext)(EGLDisplay, EGLConfig, EGLContext, const EGLint*) = nullptr;
    EGLBoolean (*MakeCurrent)(EGLDisplay, EGLSurface, EGLSurface, EGLContext) = nullptr;
    void* (*GetProcAddress)(const char*) = nullptr;
    // GL
    void (*GenTextures)(GLsizei, GLuint*) = nullptr;
    void (*BindTexture)(GLenum, GLuint) = nullptr;
    void (*TexParameteri)(GLenum, GLenum, GLint) = nullptr;
    void (*TexImage2D)(GLenum, GLint, GLint, GLsizei, GLsizei, GLint, GLenum, GLenum, const void*) = nullptr;
    void (*PixelStorei)(GLenum, GLint) = nullptr;
    void (*Finish)() = nullptr;

    EGLDisplay dpy = nullptr;
    EGLContext ctx = nullptr;
    EGLSurface surf = nullptr;
    std::string why;            // empty when ready

    template <class F>
    bool sym(void* lib, const char* name, F& f) {
        f = reinterpret_cast<F>(dlsym(lib, name));
        if (!f && GetProcAddress) f = reinterpret_cast<F>(GetProcAddress(name));
        if (!f) why = std::string("missing ") + name;
        return f != nullptr;
    }

    bool start() {
        void* egl = dlopen("libEGL.so.1", RTLD_NOW | RTLD_GLOBAL);
        if (!egl) return (why = "no libEGL.so.1"), false;
        void* gl = dlopen("libGL.so.1", RTLD_NOW | RTLD_GLOBAL);
        if (!gl) gl = dlopen("libOpenGL.so.0", RTLD_NOW | RTLD_GLOBAL);
        if (!(sym(egl, "eglGetProcAddress", GetProcAddress) && sym(egl, "eglGetDisplay", GetDisplay) &&
              sym(egl, "eglInitialize", Initialize) && sym(egl, "eglBindAPI", BindAPI) &&
              sym(egl, "eglChooseConfig", ChooseConfig) && sym(egl, "eglCreatePbufferSurface", CreatePbufferSurface) &&
              sym(egl, "eglCreateContext", CreateContext) && sym(egl, "eglMakeCurrent", MakeCurrent)))
            return false;
        void* g = gl ? gl : egl;
        if (!(sym(g, "glGenTextures", GenTextures) && sym(g, "glBindTexture", BindTexture) &&
              sym(g, "glTexParameteri", TexParameteri) && sym(g, "glTexImage2D", TexImage2D) &&
              sym(g, "glPixelStorei", PixelStorei) && sym(g, "glFinish", Finish)))
            return false;
        dpy = GetDisplay(nullptr);
        EGLint maj = 0, min = 0;
        if (!dpy || !Initialize(dpy, &maj, &min)) {   // e.g. 0x3001 (EGL_NOT_INITIALIZED) over ssh without DISPLAY
            auto get_error = reinterpret_cast<int (*)()>(dlsym(egl, "eglGetError"));
            char code[32] = "";
            if (get_error) std::snprintf(code, sizeof code, " 0x%04x", unsigned(get_error()));
            return (why = std::string("eglInitialize failed") + code), false;
        }
        if (!BindAPI(EGL_OPENGL_API)) return (why = "no desktop OpenGL in EGL"), false;
        const EGLint attrs[] = {EGL_SURFACE_TYPE, EGL_PBUFFER_BIT, EGL_RENDERABLE_TYPE, EGL_OPENGL_BIT, EGL_RED_SIZE, 8,
                                EGL_GREEN_SIZE, 8, EGL_BLUE_SIZE, 8, EGL_ALPHA_SIZE, 8, EGL_NONE};
        EGLConfig cfg = nullptr;
        EGLint n = 0;
        if (!ChooseConfig(dpy, attrs, &cfg, 1, &n) || n < 1) return (why = "no EGL config"), false;
        const EGLint pb[] = {EGL_WIDTH, 16, EGL_HEIGHT, 16, EGL_NONE};
        surf = CreatePbufferSurface(dpy, cfg, pb);
        const EGLint none[] = {EGL_NONE};
        ctx = CreateContext(dpy, cfg, nullptr, none);
        if (!ctx) return (why = "eglCreateContext failed"), false;
        if (!MakeCurrent(dpy, surf, surf, ctx)) return (why = "eglMakeCurrent failed"), false;
        return true;
    }

    GLuint texture() {
        GLuint t = 0;
        GenTextures(1, &t);
        BindTexture(GL_TEXTURE_2D, t);
        TexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR);
        TexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
        return t;
    }

    void upload(GLuint t, int w, int h, const unsigned char* rgba) {
        BindTexture(GL_TEXTURE_2D, t);
        PixelStorei(GL_UNPACK_ALIGNMENT, 1);
        TexImage2D(GL_TEXTURE_2D, 0, GL_RGBA8, w, h, 0, GL_RGBA, GL_UNSIGNED_BYTE, rgba);
        Finish();               // the texture is complete before SteamVR copies it
    }
};

// A raw picture from the app: uint32 width, uint32 height (little-endian), then width*height RGBA bytes.
inline bool read_rgba(const std::string& path, int& w, int& h, std::vector<unsigned char>& px) {
    FILE* f = std::fopen(path.c_str(), "rb");
    if (!f) return false;
    uint32_t hdr[2] = {0, 0};
    bool ok = std::fread(hdr, 4, 2, f) == 2 && hdr[0] > 0 && hdr[1] > 0 && hdr[0] <= 4096 && hdr[1] <= 4096;
    if (ok) {
        w = int(hdr[0]);
        h = int(hdr[1]);
        px.resize(size_t(w) * size_t(h) * 4);
        ok = std::fread(px.data(), 1, px.size(), f) == px.size();
    }
    std::fclose(f);
    return ok;
}

}  // namespace glt
