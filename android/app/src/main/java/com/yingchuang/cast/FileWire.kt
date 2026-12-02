package com.yingchuang.cast

import android.content.ContentValues
import android.content.Context
import android.net.Uri
import android.os.Build
import android.provider.MediaStore
import android.provider.OpenableColumns
import android.util.Log
import java.io.ByteArrayOutputStream
import java.io.DataInputStream
import java.io.DataOutputStream
import java.io.File
import java.io.InputStream

/**
 * 伴侣通道里的文件传输。
 *
 * 复用视频那条 TCP：帧类型 4，payload 第一个字节是子类型
 *   0 开始：[2B 文件名长度][文件名 UTF-8][8B 文件大小]
 *   1 数据：原始字节（64KB 一块）
 *   2 结束：无内容
 * 顺序写入，不需要额外的编号 —— 一次只传一个文件，发送端排队。
 */
object FileWire {
    const val SUB_BEGIN = 0
    const val SUB_CHUNK = 1
    const val SUB_END = 2
    const val CHUNK = 64 * 1024

    fun beginFrame(name: String, size: Long): ByteArray {
        val nameBytes = name.toByteArray(Charsets.UTF_8)
        val buf = ByteArrayOutputStream(1 + 2 + nameBytes.size + 8)
        DataOutputStream(buf).use { out ->
            out.writeByte(SUB_BEGIN)
            out.writeShort(nameBytes.size)
            out.write(nameBytes)
            out.writeLong(size)
        }
        return buf.toByteArray()
    }

    fun endFrame(): ByteArray = byteArrayOf(SUB_END.toByte())

    /** 解析开始帧，格式不对返回 null。 */
    fun parseBegin(payload: ByteArray): Pair<String, Long>? {
        if (payload.size < 3 || payload[0].toInt() != SUB_BEGIN) return null
        return runCatching {
            val input = DataInputStream(payload.inputStream())
            input.readByte()
            val nameLen = input.readUnsignedShort()
            val nameBytes = ByteArray(nameLen)
            input.readFully(nameBytes)
            val size = input.readLong()
            String(nameBytes, Charsets.UTF_8) to size
        }.getOrNull()
    }
}

/** 电脑发来的文件落在系统「下载 / MirrorDeck」里，用相册、文件管理器都能看到。 */
class FileReceiver(private val ctx: Context) {
    companion object {
        const val TAG = "FileReceiver"
        const val RELATIVE_PATH = "Download/MirrorDeck"
    }

    private var uri: Uri? = null
    private var out: java.io.OutputStream? = null
    private var name = ""
    private var written = 0L
    private var total = 0L

    /** 收完一个文件回调：文件名。 */
    var onDone: ((String) -> Unit)? = null
    var onError: ((String) -> Unit)? = null

    fun onFrame(payload: ByteArray) {
        if (payload.isEmpty()) return
        when (payload[0].toInt()) {
            FileWire.SUB_BEGIN -> {
                closeQuietly(finish = false)
                val (n, size) = FileWire.parseBegin(payload) ?: return
                name = n
                total = size
                written = 0
                runCatching { open(n) }.onFailure {
                    onError?.invoke("无法写入下载目录：${it.message}")
                }
            }
            FileWire.SUB_CHUNK -> {
                val stream = out ?: return
                runCatching {
                    stream.write(payload, 1, payload.size - 1)
                    written += payload.size - 1
                }.onFailure {
                    onError?.invoke("写入失败：${it.message}")
                    closeQuietly(finish = false)
                }
            }
            FileWire.SUB_END -> {
                val done = name
                closeQuietly(finish = true)
                if (done.isNotEmpty()) onDone?.invoke(done)
            }
        }
    }

    private fun open(fileName: String) {
        val safe = fileName.replace('/', '_').replace('\\', '_').ifBlank { "文件" }
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            val values = ContentValues().apply {
                put(MediaStore.Downloads.DISPLAY_NAME, safe)
                put(MediaStore.Downloads.MIME_TYPE, mimeOf(safe))
                put(MediaStore.Downloads.RELATIVE_PATH, RELATIVE_PATH)
                put(MediaStore.Downloads.IS_PENDING, 1)
            }
            val target = ctx.contentResolver.insert(
                MediaStore.Downloads.EXTERNAL_CONTENT_URI, values
            ) ?: throw IllegalStateException("系统没有给出下载位置")
            uri = target
            out = ctx.contentResolver.openOutputStream(target)
                ?: throw IllegalStateException("打开输出流失败")
        } else {
            val dir = File(
                android.os.Environment.getExternalStoragePublicDirectory(
                    android.os.Environment.DIRECTORY_DOWNLOADS
                ),
                "MirrorDeck"
            ).apply { mkdirs() }
            val f = File(dir, safe)
            uri = null
            out = f.outputStream()
        }
        Log.i(TAG, "receiving $safe ($total bytes)")
    }

    private fun closeQuietly(finish: Boolean) {
        runCatching { out?.flush() }
        runCatching { out?.close() }
        out = null
        val target = uri
        if (finish && target != null && Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            runCatching {
                ctx.contentResolver.update(
                    target,
                    ContentValues().apply { put(MediaStore.Downloads.IS_PENDING, 0) },
                    null,
                    null,
                )
            }
        }
        uri = null
        name = ""
    }

    fun mimeOf(fileName: String): String = when (fileName.substringAfterLast('.', "").lowercase()) {
        "jpg", "jpeg" -> "image/jpeg"
        "png" -> "image/png"
        "gif" -> "image/gif"
        "webp" -> "image/webp"
        "mp4" -> "video/mp4"
        "mkv" -> "video/x-matroska"
        "mp3" -> "audio/mpeg"
        "pdf" -> "application/pdf"
        "txt" -> "text/plain"
        "zip" -> "application/zip"
        "apk" -> "application/vnd.android.package-archive"
        else -> "application/octet-stream"
    }
}

/** 手机 → 电脑：把选中的相册项/文件按 64KB 块推过去，界面能看到百分比。 */
class FileSender(private val ctx: Context) {

    data class Item(val uri: Uri, val name: String, val size: Long)

    fun resolve(uri: Uri): Item {
        var name = "文件"
        var size = 0L
        runCatching {
            ctx.contentResolver.query(uri, null, null, null, null)?.use { c ->
                if (c.moveToFirst()) {
                    val ni = c.getColumnIndex(OpenableColumns.DISPLAY_NAME)
                    val si = c.getColumnIndex(OpenableColumns.SIZE)
                    if (ni >= 0) name = c.getString(ni) ?: name
                    if (si >= 0) size = c.getLong(si)
                }
            }
        }
        if (size <= 0L) {
            runCatching {
                ctx.contentResolver.openAssetFileDescriptor(uri, "r")?.use { size = it.length }
            }
        }
        return Item(uri, name, size)
    }

    fun send(
        net: NetClient,
        items: List<Item>,
        onProgress: (index: Int, name: String, sent: Long, total: Long) -> Unit,
        isCancelled: () -> Boolean,
    ): Int {
        var done = 0
        for ((idx, item) in items.withIndex()) {
            if (isCancelled()) break
            val input: InputStream = runCatching {
                ctx.contentResolver.openInputStream(item.uri)
            }.getOrNull() ?: continue
            var sent = 0L
            try {
                input.use { stream ->
                    val begin = FileWire.beginFrame(item.name, item.size)
                    net.sendFileFrame(begin, 0, begin.size)
                    val buf = ByteArray(FileWire.CHUNK)
                    while (true) {
                        if (isCancelled()) return done
                        val n = stream.read(buf)
                        if (n <= 0) break
                        val frame = ByteArray(n + 1)
                        frame[0] = FileWire.SUB_CHUNK.toByte()
                        System.arraycopy(buf, 0, frame, 1, n)
                        net.sendFileFrame(frame, 0, frame.size)
                        sent += n
                        onProgress(idx, item.name, sent, item.size)
                    }
                    val end = FileWire.endFrame()
                    net.sendFileFrame(end, 0, end.size)
                }
                done++
            } catch (e: Exception) {
                Log.w(FileReceiver.TAG, "send ${item.name} failed", e)
            }
        }
        return done
    }
}
