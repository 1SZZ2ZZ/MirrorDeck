package com.yingchuang.cast

import android.content.Context
import android.content.Intent
import org.json.JSONObject

/**
 * 电脑端「接续相机」：不是悄悄在后台开摄像头，而是把手机 App 切到相机页。
 *
 * 手机 App 必须还活着（MainActivity 没被系统回收）；如果只是退到后台，
 * 会带着 EXTRA_OPEN_CAMERA 把 Activity 拉回来，onResume 再落到相机页。
 */
object CameraLauncher {

    fun open(ctx: Context): JSONObject {
        val act = MainActivity.current
            ?: return JSONObject()
                .put("ok", false)
                .put("need", "app")
                .put("msg", "手机 App 还没打开，请先打开 MirrorDeck 再点「接续相机」")

        if (MainActivity.foreground) {
            act.runOnUiThread { act.openCameraPageFromPc() }
            return JSONObject().put("ok", true).put("msg", "已在手机打开相机")
        }

        val intent = Intent(ctx, MainActivity::class.java).apply {
            addFlags(
                Intent.FLAG_ACTIVITY_NEW_TASK or
                    Intent.FLAG_ACTIVITY_SINGLE_TOP or
                    Intent.FLAG_ACTIVITY_CLEAR_TOP
            )
            putExtra(MainActivity.EXTRA_OPEN_CAMERA, true)
        }
        val launched = runCatching {
            ctx.startActivity(intent)
            true
        }.getOrDefault(false)

        if (!launched) {
            // 个别系统拦后台启动 Activity，至少把「下次回到前台直接进相机」记下来
            act.openCameraPageFromPc()
            return JSONObject()
                .put("ok", true)
                .put("msg", "已切换，回到手机 App 就会进入相机")
        }
        return JSONObject().put("ok", true).put("msg", "已在手机打开相机")
    }
}
