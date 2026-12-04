package com.yingchuang.cast

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent

/**
 * 数据线通道的兜底：电脑端没连伴侣通道时，用
 * adb shell am broadcast -a com.yingchuang.cast.PHONE --es act torch --ez on true
 * 直接驱动手机，不要求 App 在前台。
 */
class PhoneCmdReceiver : BroadcastReceiver() {
    override fun onReceive(ctx: Context, intent: Intent) {
        val act = intent.getStringExtra("act") ?: return
        val on = intent.getBooleanExtra("on", false)
        runCatching {
            when (act) {
                "torch" -> PhoneControls.torch(ctx, on)
                "dnd" -> PhoneControls.setDnd(ctx, on)
                "ring" -> PhoneControls.ring(ctx, on)
                "settings" -> PhoneControls.openPanel(ctx, intent.getStringExtra("panel") ?: "")
                "type" -> PhoneControls.typeText(intent.getStringExtra("text") ?: "")
                "ime" -> PhoneControls.imeText(
                    ctx,
                    intent.getStringExtra("op") ?: "text",
                    intent.getStringExtra("text") ?: "",
                    intent.getIntExtra("count", 1),
                )
                "ime-status" -> PhoneControls.imeStatus(ctx)
                "open" -> PhoneControls.openUrl(ctx, intent.getStringExtra("url") ?: "")
                "stop-ring" -> PhoneControls.stopRing()
                else -> Unit
            }
        }
    }
}
