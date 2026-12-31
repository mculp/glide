#ifndef DD_PRECISION_CAPTURE_H
#define DD_PRECISION_CAPTURE_H

#ifdef __cplusplus
extern "C" {
#endif

// The expected AX frame uses global top-left coordinates in logical points.
// Supply at least outW * outH * 4 writable bytes. On 0, rows contain packed
// sRGB RGBA pixels in top-to-bottom order. Only use the buffer on success.
int DDGrab(int pid, unsigned int windowID, double x, double y, double w, double h, int outW, int outH,
           void *rgba);
// Static diagnostic for the last DDGrab on this thread. Empty on success.
const char *DDGrabError(void);
// Release the cached filter and configuration. No image is cached.
void DDGrabClear(void);

#ifdef __cplusplus
}
#endif
#endif
