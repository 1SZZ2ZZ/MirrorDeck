package com.yingchuang.cast

import android.app.Notification
import android.content.ComponentName
import android.content.Context
import android.media.MediaMetadata
import android.media.session.MediaController
import android.media.session.MediaSessionManager
import android.media.session.PlaybackState
import android.service.notification.NotificationListenerService
import android.util.Log

/**
 * 把手机上“正在播放的视频”暴露给电脑端：读进度、暂停/继续、跳转。
 *
 * 用的是系统公开的 MediaSession 通道（需要用户授予「通知使用权」），
 * 不依赖无障碍点击，也不会因为某个 App 换了播放器内核就失效。
 */
object MediaBridge {

    private const val TAG = "MediaBridge"

    /** 通知监听服务是否已连上（等价于权限已授予）。 */
    @Volatile
    var connected = false

    private fun controllers(ctx: Context): List<MediaController> {
        return try {
            val msm = ctx.getSystemService(Context.MEDIA_SESSION_SERVICE) as MediaSessionManager
            val comp = ComponentName(ctx, MediaListenerService::class.java)
            msm.getActiveSessions(comp)
        } catch (e: SecurityException) {
            Log.w(TAG, "no notification access", e)
            emptyList()
        } catch (e: Exception) {
            Log.w(TAG, "sessions failed", e)
            emptyList()
        }
    }

    private fun pick(ctx: Context): MediaController? {
        val list = controllers(ctx)
        return list.firstOrNull { it.playbackState?.state == PlaybackState.STATE_PLAYING }
            ?: list.firstOrNull { (it.metadata?.getLong(MediaMetadata.METADATA_KEY_DURATION) ?: 0L) > 0 }
    }

    /** 返回 (是否在播, 位置 ms, 时长 ms)；读不到时长时 duration=0。 */
    fun snapshot(ctx: Context): Triple<Boolean, Long, Long> {
        val c = pick(ctx) ?: return Triple(false, 0L, 0L)
        val dur = c.metadata?.getLong(MediaMetadata.METADATA_KEY_DURATION) ?: 0L
        var pos = c.playbackState?.position ?: 0L
        if (pos < 0) pos = 0
        val playing = c.playbackState?.state == PlaybackState.STATE_PLAYING
        return Triple(playing, pos, dur)
    }

    /** act: play_pause / play / pause / seek(ratio) / skip(sec) */
    fun command(ctx: Context, act: String, ratio: Float, sec: Int): Boolean {
        val c = pick(ctx) ?: return false
        val tc = c.transportControls ?: return false
        val state = c.playbackState
        val playing = state?.state == PlaybackState.STATE_PLAYING
        val dur = c.metadata?.getLong(MediaMetadata.METADATA_KEY_DURATION) ?: 0L
        var pos = state?.position ?: 0L
        if (pos < 0) pos = 0
        return try {
            when (act) {
                "play_pause" -> if (playing) tc.pause() else tc.play()
                "play" -> tc.play()
                "pause" -> tc.pause()
                "next" -> tc.skipToNext()
                "prev" -> tc.skipToPrevious()
                "seek" -> {
                    val target = (dur * ratio.coerceIn(0f, 1f)).toLong()
                    if (dur > 0) tc.seekTo(target) else tc.seekTo(pos)
                }
                "skip" -> tc.seekTo((pos + sec * 1000L).coerceIn(0L, if (dur > 0) dur else Long.MAX_VALUE))
                else -> false
            }
            true
        } catch (e: Exception) {
            Log.w(TAG, "command $act failed", e)
            false
        }
    }
}

class MediaListenerService : NotificationListenerService() {
    override fun onListenerConnected() {
        MediaBridge.connected = true
    }

    override fun onListenerDisconnected() {
        MediaBridge.connected = false
    }

    override fun onNotificationPosted(sbn: android.service.notification.StatusBarNotification?) {
        // 状态由电脑端轮询 MediaSession 获取，这里不需要额外处理
    }

    override fun onNotificationRemoved(sbn: android.service.notification.StatusBarNotification?) = Unit
}
