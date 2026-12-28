package fr.garminvhf.collarmap

import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.atan2
import kotlin.math.cos
import kotlin.math.roundToInt
import kotlin.math.sin
import kotlin.math.sqrt

data class CollarFix(
    val lat: Double,
    val lon: Double,
    val hdr: Int,
    val hexPayload: String,
    val durationMs: Double
)

/**
 * Demodulateur streaming 2-FSK 1500 sym/s sur 162.250 MHz (HackRF centre a 162.150 MHz @ 2 MS/s).
 * Offset = +100 kHz => periode exacte de 20 echantillons pour le melangeur + decimation par 20 -> 100 kS/s.
 */
class GarminDemodulator(
    @Volatile var refLat: Double = 45.0,
    @Volatile var refLon: Double = 4.0
) {
    private val fsDecim = 100_000
    private val baud = 1500.0
    private val stepDeg = 360.0 / (1L shl 24).toDouble()

    // Table precalculee pour exp(-j * 2 * pi * 100e3 / 2e6 * k) sur k = 0..19
    private val mixCos = DoubleArray(20) { k -> cos(2.0 * PI * k / 20.0) }
    private val mixSin = DoubleArray(20) { k -> -sin(2.0 * PI * k / 20.0) }

    private var decimBufI = DoubleArray(150_000)
    private var decimBufQ = DoubleArray(150_000)
    private var decimLen = 0
    private var samplePhase = 0
    private var accI = 0.0
    private var accQ = 0.0

    @Synchronized
    fun feed(rawBytes: ByteArray, length: Int, onFix: (CollarFix) -> Unit) {
        val pairs = length / 2
        for (p in 0 until pairs) {
            val iVal = rawBytes[p * 2].toDouble()
            val qVal = rawBytes[p * 2 + 1].toDouble()
            val c = mixCos[samplePhase]
            val s = mixSin[samplePhase]

            // (i + j*q) * (c + j*s)
            accI += iVal * c - qVal * s
            accQ += iVal * s + qVal * c
            samplePhase++

            if (samplePhase == 20) {
                if (decimLen >= decimBufI.size) {
                    processBuffer(onFix)
                }
                decimBufI[decimLen] = accI / 20.0
                decimBufQ[decimLen] = accQ / 20.0
                decimLen++
                accI = 0.0
                accQ = 0.0
                samplePhase = 0
            }
        }

        // Traite des qu'on a >= 0.6 s (60 000 echantillons @ 100 kHz)
        if (decimLen >= 60_000) {
            processBuffer(onFix)
        }
    }

    private fun processBuffer(onFix: (CollarFix) -> Unit) {
        if (decimLen < 12_000) return
        val amp = DoubleArray(decimLen)
        var maxAmp = 0.0
        for (k in 0 until decimLen) {
            val a = sqrt(decimBufI[k] * decimBufI[k] + decimBufQ[k] * decimBufQ[k])
            amp[k] = a
            if (a > maxAmp) maxAmp = a
        }

        // Mediane approchee par echantillonnage rapide
        val sampleStep = (decimLen / 200).coerceAtLeast(1)
        val sub = DoubleArray(decimLen / sampleStep)
        for (idx in sub.indices) sub[idx] = amp[idx * sampleStep]
        sub.sort()
        val medAmp = sub[sub.size / 2]

        val thr = maxOf(medAmp * 5.0, maxAmp * 0.25)
        if (maxAmp >= medAmp * 4.0 && thr > 0.0) {
            var inBurst = false
            var start = 0
            var lastActive = 0
            for (k in 0 until decimLen) {
                if (amp[k] > thr) {
                    if (!inBurst) {
                        inBurst = true
                        start = k
                    }
                    lastActive = k
                } else if (inBurst && k - lastActive > 500) { // gap > 5 ms
                    decodeWindow(start, lastActive, onFix)
                    inBurst = false
                }
            }
            if (inBurst) {
                decodeWindow(start, lastActive, onFix)
            }
        }

        // Garde 120 ms (12 000 echantillons) de chevauchement
        val keep = 12_000.coerceAtMost(decimLen)
        System.arraycopy(decimBufI, decimLen - keep, decimBufI, 0, keep)
        System.arraycopy(decimBufQ, decimLen - keep, decimBufQ, 0, keep)
        decimLen = keep
    }

    private fun decodeWindow(start: Int, end: Int, onFix: (CollarFix) -> Unit) {
        val len = end - start + 1
        val durMs = len * 1000.0 / fsDecim
        if (durMs < 55.0 || durMs > 85.0 || len < 100) return

        val instF = DoubleArray(len - 1)
        for (k in 0 until len - 1) {
            val i0 = decimBufI[start + k]
            val q0 = decimBufQ[start + k]
            val i1 = decimBufI[start + k + 1]
            val q1 = decimBufQ[start + k + 1]
            // (i1 + j q1) * (i0 - j q0)
            val re = i1 * i0 + q1 * q0
            val im = q1 * i0 - i1 * q0
            instF[k] = atan2(im, re) * fsDecim / (2.0 * PI)
        }

        val preLen = minOf(2000, instF.size)
        var dc = 0.0
        for (k in 0 until preLen) dc += instF[k]
        dc /= preLen
        for (k in instF.indices) instF[k] -= dc

        val sps = fsDecim / baud
        var bestPhase = 0.0
        var bestScore = -1.0
        for (step in 0 until 100) {
            val ph = step * sps / 100.0
            var score = 0.0
            for (b in 0 until 100) {
                val idx = (ph + b * sps).roundToInt()
                if (idx >= instF.size) break
                score += abs(instF[idx])
            }
            if (score > bestScore) {
                bestScore = score
                bestPhase = ph
            }
        }

        val nBits = ((instF.size - bestPhase) / sps).toInt()
        if (nBits < 80) return
        val sb = StringBuilder(nBits)
        for (b in 0 until nBits) {
            val idx = (bestPhase + b * sps).roundToInt()
            if (idx in instF.indices) {
                sb.append(if (instF[idx] > 0.0) '1' else '0')
            }
        }
        val bits = sb.toString()
        val syncPos = bits.indexOf("10110100", startIndex = 16)
        if (syncPos == -1) return

        val body = bits.substring(syncPos + 8)
        if (body.length < 44) return

        val hdr = body.substring(0, 8).toInt(2)
        val latRaw = body.substring(8, 25).toInt(2)
        val lonRaw = body.substring(25, 44).toInt(2)

        val lat = resolveCoord(latRaw, 17, refLat)
        val lon = resolveCoord(lonRaw, 19, refLon)

        val nBytes = body.length / 8
        val hexParts = ArrayList<String>(nBytes)
        for (j in 0 until nBytes) {
            val byteVal = body.substring(j * 8, (j + 1) * 8).toInt(2)
            hexParts.add("%02x".format(byteVal))
        }

        onFix(CollarFix(lat, lon, hdr, hexParts.joinToString(" "), durMs))
    }

    private fun resolveCoord(valBits: Int, width: Int, ref: Double): Double {
        val period = (1L shl width).toDouble() * stepDeg
        val k = ((ref - valBits * stepDeg) / period).roundToInt()
        return valBits * stepDeg + k * period
    }
}
