package fr.garminvhf.collarmap

import android.hardware.usb.UsbConstants
import android.hardware.usb.UsbDevice
import android.hardware.usb.UsbDeviceConnection
import android.hardware.usb.UsbEndpoint
import android.hardware.usb.UsbInterface
import android.hardware.usb.UsbManager
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.util.concurrent.atomic.AtomicBoolean

class HackrfUsb(
    private val usbManager: UsbManager,
    private val device: UsbDevice
) {
    private var connection: UsbDeviceConnection? = null
    private var usbInterface: UsbInterface? = null
    private var bulkIn: UsbEndpoint? = null
    private val running = AtomicBoolean(false)
    private var rxThread: Thread? = null

    companion object {
        const val VENDOR_ID = 0x1d50
        const val PRODUCT_ID_ONE = 0x6089
        const val PRODUCT_ID_JAWBREAKER = 0x604b

        private const val REQ_SET_TRANSCEIVER_MODE = 1
        private const val REQ_SAMPLE_RATE_SET = 6
        private const val REQ_BASEBAND_BW_SET = 7
        private const val REQ_SET_FREQ = 16
        private const val REQ_AMP_ENABLE = 17
        private const val REQ_SET_LNA_GAIN = 19
        private const val REQ_SET_VGA_GAIN = 20

        private const val USB_OUT_VENDOR = 0x40
        private const val USB_IN_VENDOR = 0xC0
        private const val TIMEOUT_MS = 1000
    }

    fun openAndConfigure(
        freqHz: Long = 162_150_000L,
        sampleRateHz: Int = 2_000_000,
        lnaGain: Int = 16,
        vgaGain: Int = 16
    ): Boolean {
        val conn = usbManager.openDevice(device) ?: return false
        val intf = device.getInterface(0)
        if (!conn.claimInterface(intf, true)) {
            conn.close()
            return false
        }

        var inEp: UsbEndpoint? = null
        for (i in 0 until intf.endpointCount) {
            val ep = intf.getEndpoint(i)
            if (ep.direction == UsbConstants.USB_DIR_IN &&
                ep.type == UsbConstants.USB_ENDPOINT_XFER_BULK
            ) {
                inEp = ep
                break
            }
        }
        if (inEp == null) {
            conn.releaseInterface(intf)
            conn.close()
            return false
        }

        connection = conn
        usbInterface = intf
        bulkIn = inEp

        setSampleRate(conn, sampleRateHz)
        setBasebandFilterBandwidth(conn, 1_750_000)
        setFrequency(conn, freqHz)
        setAmpEnable(conn, false)
        setLnaGain(conn, lnaGain)
        setVgaGain(conn, vgaGain)
        return true
    }

    fun startRx(onSamples: (ByteArray, Int) -> Unit, onError: (String) -> Unit) {
        val conn = connection ?: run {
            onError("Connexion USB non ouverte")
            return
        }
        val ep = bulkIn ?: run {
            onError("Endpoint bulk IN introuvable")
            return
        }

        val rc = conn.controlTransfer(USB_OUT_VENDOR, REQ_SET_TRANSCEIVER_MODE, 1, 0, null, 0, TIMEOUT_MS)
        if (rc < 0) {
            onError("Impossible de passer le HackRF en mode RX ($rc)")
            return
        }

        running.set(true)
        rxThread = Thread {
            val buf = ByteArray(16384 * 16) // 256 KB chunks (~64 ms @ 2 MS/s)
            try {
                while (running.get()) {
                    val n = conn.bulkTransfer(ep, buf, buf.size, 1000)
                    if (n > 0) {
                        onSamples(buf, n)
                    } else if (n < 0 && running.get()) {
                        onError("Erreur lecture USB bulk ($n)")
                        break
                    }
                }
            } finally {
                conn.controlTransfer(USB_OUT_VENDOR, REQ_SET_TRANSCEIVER_MODE, 0, 0, null, 0, TIMEOUT_MS)
            }
        }.apply {
            name = "HackrfRxThread"
            start()
        }
    }

    fun stopAndClose() {
        running.set(false)
        rxThread?.join(1200)
        rxThread = null
        connection?.let { conn ->
            conn.controlTransfer(USB_OUT_VENDOR, REQ_SET_TRANSCEIVER_MODE, 0, 0, null, 0, TIMEOUT_MS)
            usbInterface?.let { conn.releaseInterface(it) }
            conn.close()
        }
        connection = null
        usbInterface = null
        bulkIn = null
    }

    private fun setSampleRate(conn: UsbDeviceConnection, rateHz: Int) {
        val payload = ByteBuffer.allocate(8).order(ByteOrder.LITTLE_ENDIAN)
            .putInt(rateHz)
            .putInt(1)
            .array()
        conn.controlTransfer(USB_OUT_VENDOR, REQ_SAMPLE_RATE_SET, 0, 0, payload, 8, TIMEOUT_MS)
    }

    private fun setBasebandFilterBandwidth(conn: UsbDeviceConnection, bwHz: Int) {
        val wVal = bwHz and 0xFFFF
        val wIdx = (bwHz ushr 16) and 0xFFFF
        conn.controlTransfer(USB_OUT_VENDOR, REQ_BASEBAND_BW_SET, wVal, wIdx, null, 0, TIMEOUT_MS)
    }

    private fun setFrequency(conn: UsbDeviceConnection, freqHz: Long) {
        val mhz = (freqHz / 1_000_000L).toInt()
        val hz = (freqHz % 1_000_000L).toInt()
        val payload = ByteBuffer.allocate(8).order(ByteOrder.LITTLE_ENDIAN)
            .putInt(mhz)
            .putInt(hz)
            .array()
        conn.controlTransfer(USB_OUT_VENDOR, REQ_SET_FREQ, 0, 0, payload, 8, TIMEOUT_MS)
    }

    private fun setAmpEnable(conn: UsbDeviceConnection, enable: Boolean) {
        conn.controlTransfer(USB_OUT_VENDOR, REQ_AMP_ENABLE, if (enable) 1 else 0, 0, null, 0, TIMEOUT_MS)
    }

    private fun setLnaGain(conn: UsbDeviceConnection, gainDb: Int) {
        val ret = ByteArray(1)
        conn.controlTransfer(USB_IN_VENDOR, REQ_SET_LNA_GAIN, 0, gainDb.coerceIn(0, 40), ret, 1, TIMEOUT_MS)
    }

    private fun setVgaGain(conn: UsbDeviceConnection, gainDb: Int) {
        val ret = ByteArray(1)
        conn.controlTransfer(USB_IN_VENDOR, REQ_SET_VGA_GAIN, 0, gainDb.coerceIn(0, 62), ret, 1, TIMEOUT_MS)
    }
}
