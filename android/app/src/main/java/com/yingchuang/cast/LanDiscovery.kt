package com.yingchuang.cast

import android.content.Context
import android.net.wifi.WifiManager
import android.util.Log
import org.json.JSONObject
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.InetAddress
import java.net.InetSocketAddress
import java.net.NetworkInterface
import java.net.SocketTimeoutException

/** 同网段里搜到的一台电脑。verified = 电脑已经用配对码确认过是我们。 */
data class PcBeacon(
    val name: String,
    val host: String,
    val port: Int,
    val verified: Boolean,
    /** 电脑的稳定标识（主机名 + 网卡 MAC 派生），同名电脑靠它分开 */
    val id: String = "",
    /** 电脑正停在配对页，允许"点一下就连接" */
    val open: Boolean = false,
    /** 一次性连接令牌，两分钟作废；为空表示还得输配对码 */
    val token: String = "",
)

/**
 * 输配对码时的局域网发现。
 *
 * 双向两条路：
 *  1) 手机主动发 {"t":"mirror-probe","code":"123456"}，码对的那台电脑回 mirror-here（verified）；
 *     码错回 mirror-deny，这样"码错了"和"没人应"能分开告诉用户。码为空时回一张名片。
 *  2) 电脑每 3 秒（带抖动）自己广播一次 {"t":"mirror-beacon"}。
 *     有些电脑的防火墙挡了 UDP 入站，收不到 1) 的应答，但能听到这个，
 *     手机拿到 IP 后照常走 TCP 验身，连不上就是码不对。
 *     电脑停在配对页时广播里还带一个两分钟有效的短令牌，点列表项就能直接连。
 */
object LanDiscovery {
    private const val TAG = "LanDiscovery"
    const val PORT = 8789

    data class Result(val beacons: List<PcBeacon>, val denied: Boolean)

    fun find(ctx: Context, code: String, timeoutMs: Long = 2200L): Result {
        val verified = LinkedHashMap<String, PcBeacon>()
        val heard = LinkedHashMap<String, PcBeacon>()
        var denied = false
        val targets = broadcastTargets(ctx)
        val payload = JSONObject().apply {
            put("t", "mirror-probe")
            put("code", code)
            put("v", 1)
        }.toString().toByteArray(Charsets.UTF_8)

        try {
            val sock = DatagramSocket(null)
            sock.reuseAddress = true
            sock.broadcast = true
            sock.bind(InetSocketAddress(PORT))
            sock.soTimeout = 250
            sock.use {
                val buf = ByteArray(2048)
                val startedAt = System.currentTimeMillis()
                var lastSent = 0L
                while (System.currentTimeMillis() - startedAt < timeoutMs) {
                    val now = System.currentTimeMillis()
                    if (now - lastSent > 400) {
                        for (addr in targets) {
                            runCatching {
                                sock.send(DatagramPacket(payload, payload.size, addr, PORT))
                            }
                        }
                        lastSent = now
                    }
                    val pkt = DatagramPacket(buf, buf.size)
                    try {
                        sock.receive(pkt)
                    } catch (e: SocketTimeoutException) {
                        continue
                    }
                    val text = String(pkt.data, 0, pkt.length, Charsets.UTF_8)
                    val json = runCatching { JSONObject(text) }.getOrNull() ?: continue
                    val type = json.optString("t")
                    if (type != "mirror-here" && type != "mirror-beacon" &&
                        type != "mirror-deny"
                    ) {
                        continue
                    }
                    if (type == "mirror-deny") {
                        denied = true
                        continue
                    }
                    val host = json.optString("ip").ifBlank {
                        pkt.address?.hostAddress.orEmpty()
                    }
                    if (host.isEmpty()) continue
                    val item = PcBeacon(
                        json.optString("name", "电脑"),
                        host,
                        json.optInt("port", 8788),
                        // 空码探测回的名片不算"已验证"，只有拿配对码问到的才算
                        type == "mirror-here" && code.isNotBlank(),
                        json.optString("id"),
                        json.optInt("open", 0) == 1,
                        json.optString("token"),
                    )
                    // 同一台电脑可能从两块网卡、两个广播地址各回一次，按 id 收口
                    val key = item.id.ifBlank { item.host }
                    if (item.verified) verified[key] = item
                    else heard.putIfAbsent(key, item)
                }
            }
        } catch (e: Exception) {
            Log.w(TAG, "discovery failed", e)
        }
        // 已验证的优先；没验过的只保留验证失败的那些（同一台电脑不去重出错）
        val out = ArrayList<PcBeacon>(verified.values)
        for ((key, b) in heard) {
            if (!verified.containsKey(key)) out.add(b)
        }
        return Result(out, denied)
    }

    /** 广播目标：255.255.255.255 + 各网卡广播地址 + Wi-Fi 子网广播（部分机型只给后者）。 */
    private fun broadcastTargets(ctx: Context): List<InetAddress> {
        val out = LinkedHashSet<InetAddress>()
        runCatching { out.add(InetAddress.getByName("255.255.255.255")) }
        runCatching {
            for (nif in NetworkInterface.getNetworkInterfaces()) {
                if (!nif.isUp || nif.isLoopback) continue
                for (ia in nif.interfaceAddresses) {
                    ia.broadcast?.let { out.add(it) }
                }
            }
        }
        runCatching {
            val wm = ctx.applicationContext.getSystemService(Context.WIFI_SERVICE) as WifiManager
            @Suppress("DEPRECATION")
            val dhcp = wm.dhcpInfo ?: return@runCatching
            val ip = dhcp.ipAddress
            val mask = dhcp.netmask
            if (ip != 0 && mask != 0) {
                val bcast = (ip and mask) or mask.inv()
                out.add(InetAddress.getByAddress(leBytes(bcast)))
            }
        }
        return out.toList()
    }

    private fun leBytes(v: Int): ByteArray = byteArrayOf(
        (v and 0xFF).toByte(),
        ((v ushr 8) and 0xFF).toByte(),
        ((v ushr 16) and 0xFF).toByte(),
        ((v ushr 24) and 0xFF).toByte(),
    )
}
