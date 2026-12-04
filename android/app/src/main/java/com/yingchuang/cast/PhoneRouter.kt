package com.yingchuang.cast

import android.content.Context
import org.json.JSONObject

/**
 * 把电脑端发来的 {"t":"phone","act":...} 落到真正的系统操作上，并拼好回包。
 * 投屏服务和后台待命服务共用这一份，避免两处分支慢慢跑偏。
 */
object PhoneRouter {

    fun handle(ctx: Context, msg: JSONObject): JSONObject {
        val act = msg.optString("act")
        return try {
            when (act) {
                "status" -> PhoneControls.status(ctx)
                "torch" -> PhoneControls.torch(ctx, msg.optBoolean("on"))
                "dnd" -> PhoneControls.setDnd(ctx, msg.optBoolean("on"))
                "ring" -> {
                    PhoneControls.ring(ctx, msg.optBoolean("on"))
                    JSONObject().put("ok", true)
                }
                "settings" -> {
                    val ok = PhoneControls.openPanel(ctx, msg.optString("panel"))
                    JSONObject().put("ok", ok)
                        .put("msg", if (ok) "已请求手机打开设置，没弹出就看一眼通知栏" else "打不开手机设置")
                }
                "type" -> PhoneControls.typeText(msg.optString("text"))
                "ime" -> PhoneControls.imeText(
                    ctx,
                    msg.optString("op", "text"),
                    msg.optString("text"),
                    msg.optInt("count", 1),
                )
                "ime-status" -> PhoneControls.imeStatus(ctx)
                "open" -> PhoneControls.openUrl(ctx, msg.optString("url"))
                else -> JSONObject().put("ok", false).put("msg", "手机端不认识这个操作")
            }
        } catch (e: Exception) {
            JSONObject().put("ok", false).put("msg", e.message ?: "手机端执行失败")
        }
    }
}
