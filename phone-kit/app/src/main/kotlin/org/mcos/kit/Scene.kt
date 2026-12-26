// SPDX-License-Identifier: GPL-3.0-or-later
package org.mcos.kit

import android.annotation.SuppressLint
import android.content.Context
import android.opengl.GLSurfaceView
import javax.microedition.khronos.egl.EGLConfig
import javax.microedition.khronos.opengles.GL10

/** The 3D picture behind the screens ("scene": true): phone_app.py draws it with OpenGL ES. */
@SuppressLint("ViewConstructor")
class Scene(context: Context) : GLSurfaceView(context), GLSurfaceView.Renderer {
    private var wide = 1
    private var high = 1

    init {
        setEGLContextClientVersion(3)
        setEGLConfigChooser(8, 8, 8, 0, 0, 0)
        preserveEGLContextOnPause = true
        setRenderer(this)
        renderMode = RENDERMODE_WHEN_DIRTY
    }

    override fun onSurfaceCreated(gl: GL10?, config: EGLConfig?) { App.app.python.callAttr("_scene") }
    override fun onSurfaceChanged(gl: GL10?, width: Int, height: Int) { wide = width; high = height }
    override fun onDrawFrame(gl: GL10?) { if (App.app.python.callAttr("_frame", wide, high).toBoolean()) requestRender() }
}
