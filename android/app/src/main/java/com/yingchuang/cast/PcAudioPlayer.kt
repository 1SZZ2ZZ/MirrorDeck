package com.yingchuang.cast

import android.media.AudioAttributes
import android.media.AudioFormat
import android.media.AudioTrack
import android.util.Log
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.TimeUnit

/**
 * 电脑声音回放：PC 用 WASAPI 回环抓 48 kHz / 16-bit / 立体声 PCM，
 * 这里直接写 AudioTrack，不再解码。写盘放在独立线程，网络读循环只负责入队，
 * 避免 AudioTrack 阻塞时把反向控制、心跳一起卡住。
 */
class PcAudioPlayer {
    companion object {
        private const val TAG = "PcAudioPlayer"
        private const val RATE = 48000
        private const val MAX_CHUNKS = 32
    }

    private val queue = LinkedBlockingQueue<ByteArray>(MAX_CHUNKS)
    @Volatile private var running = true
    private val thread = Thread({ loop() }, "pc-audio-out").apply {
        isDaemon = true
        start()
    }

    /** 网络线程调用：队列满了丢最旧的一块，宁可少 20 ms 也不要把延迟越堆越高。 */
    fun feed(data: ByteArray) {
        if (!running || data.isEmpty()) return
        if (!queue.offer(data)) {
            queue.poll()
            queue.offer(data)
        }
    }

    private fun loop() {
        var track: AudioTrack? = null
        try {
            while (running) {
                val chunk = queue.poll(250, TimeUnit.MILLISECONDS) ?: continue
                if (track == null) track = buildTrack()
                val t = track ?: continue
                if (t.playState != AudioTrack.PLAYSTATE_PLAYING) {
                    runCatching { t.play() }
                }
                runCatching { t.write(chunk, 0, chunk.size, AudioTrack.WRITE_BLOCKING) }
                    .onFailure { Log.w(TAG, "write failed", it) }
            }
        } catch (_: InterruptedException) {
            // stop() 唤醒
        } finally {
            runCatching { track?.pause() }
            runCatching { track?.flush() }
            runCatching { track?.release() }
        }
    }

    private fun buildTrack(): AudioTrack? {
        val min = AudioTrack.getMinBufferSize(
            RATE,
            AudioFormat.CHANNEL_OUT_STEREO,
            AudioFormat.ENCODING_PCM_16BIT
        )
        if (min <= 0) {
            Log.w(TAG, "AudioTrack min buffer = $min")
            return null
        }
        return runCatching {
            AudioTrack.Builder()
                .setAudioAttributes(
                    AudioAttributes.Builder()
                        .setUsage(AudioAttributes.USAGE_MEDIA)
                        .setContentType(AudioAttributes.CONTENT_TYPE_MUSIC)
                        .build()
                )
                .setAudioFormat(
                    AudioFormat.Builder()
                        .setEncoding(AudioFormat.ENCODING_PCM_16BIT)
                        .setSampleRate(RATE)
                        .setChannelMask(AudioFormat.CHANNEL_OUT_STEREO)
                        .build()
                )
                // 3 倍最小缓冲：20 ms 一块，约留 60~100 ms 抗 Wi-Fi 抖动
                .setBufferSizeInBytes(min * 3)
                .setTransferMode(AudioTrack.MODE_STREAM)
                .build()
                .also {
                    it.setVolume(1f)
                    it.play()
                }
        }.onFailure { Log.w(TAG, "build AudioTrack failed", it) }.getOrNull()
    }

    fun stop() {
        running = false
        queue.clear()
        thread.interrupt()
        runCatching { thread.join(600) }
    }
}
