package com.yingchuang.cast

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent

/** 开机后把后台待命拉起来，手机不用先打开 App 也能被电脑控制。 */
class BootReceiver : BroadcastReceiver() {
    override fun onReceive(ctx: Context, intent: Intent) {
        if (intent.action == Intent.ACTION_BOOT_COMPLETED) {
            BridgeService.start(ctx)
        }
    }
}
