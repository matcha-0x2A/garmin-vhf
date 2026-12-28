package fr.garminvhf.collarmap

import android.Manifest
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.PackageManager
import android.graphics.Color
import android.hardware.usb.UsbDevice
import android.hardware.usb.UsbManager
import android.location.Location
import android.location.LocationListener
import android.location.LocationManager
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.widget.Button
import android.widget.TextView
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import androidx.core.view.ViewCompat
import androidx.core.view.WindowInsetsCompat
import org.osmdroid.config.Configuration
import org.osmdroid.tileprovider.tilesource.TileSourceFactory
import org.osmdroid.util.GeoPoint
import org.osmdroid.views.MapView
import org.osmdroid.views.overlay.Marker
import org.osmdroid.views.overlay.Polyline
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

class MainActivity : AppCompatActivity() {

    private lateinit var mapView: MapView
    private lateinit var tvStatus: TextView
    private lateinit var tvTelemetry: TextView
    private lateinit var btnToggleRx: Button

    private lateinit var usbManager: UsbManager
    private var hackrf: HackrfUsb? = null
    private var isRxRunning = false

    private val demodulator = GarminDemodulator()
    private val mainHandler = Handler(Looper.getMainLooper())
    private val timeFmt = SimpleDateFormat("HH:mm:ss", Locale.getDefault())

    private var collarMarker: Marker? = null
    private var collarTrack: Polyline? = null
    private val trackPoints = ArrayList<GeoPoint>()
    private var centeredOnFix = false

    companion object {
        private const val ACTION_USB_PERMISSION = "fr.garminvhf.collarmap.USB_PERMISSION"
    }

    private val locationPermLauncher = registerForActivityResult(
        ActivityResultContracts.RequestMultiplePermissions()
    ) { perms ->
        if (perms[Manifest.permission.ACCESS_FINE_LOCATION] == true ||
            perms[Manifest.permission.ACCESS_COARSE_LOCATION] == true
        ) {
            startPhoneLocation()
        }
    }

    private val usbReceiver = object : BroadcastReceiver() {
        override fun onReceive(context: Context, intent: Intent) {
            if (intent.action == ACTION_USB_PERMISSION) {
                val granted = intent.getBooleanExtra(UsbManager.EXTRA_PERMISSION_GRANTED, false)
                val dev = if (Build.VERSION.SDK_INT >= 33) {
                    intent.getParcelableExtra(UsbManager.EXTRA_DEVICE, UsbDevice::class.java)
                } else {
                    @Suppress("DEPRECATION")
                    intent.getParcelableExtra(UsbManager.EXTRA_DEVICE)
                }
                if (granted && dev != null) {
                    startHackrf(dev)
                } else {
                    tvStatus.text = "Permission USB refusee"
                }
            }
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        Configuration.getInstance().userAgentValue = packageName
        setContentView(R.layout.activity_main)

        val rootLayout = findViewById<android.view.View>(R.id.rootLayout)
        ViewCompat.setOnApplyWindowInsetsListener(rootLayout) { v, insets ->
            val bars = insets.getInsets(WindowInsetsCompat.Type.systemBars())
            v.setPadding(bars.left, bars.top, bars.right, bars.bottom)
            insets
        }

        mapView = findViewById(R.id.mapView)
        tvStatus = findViewById(R.id.tvStatus)
        tvTelemetry = findViewById(R.id.tvTelemetry)
        btnToggleRx = findViewById(R.id.btnToggleRx)

        usbManager = getSystemService(Context.USB_SERVICE) as UsbManager

        setupMap()
        requestLocationIfNeeded()

        val filter = IntentFilter(ACTION_USB_PERMISSION)
        if (Build.VERSION.SDK_INT >= 33) {
            registerReceiver(usbReceiver, filter, RECEIVER_NOT_EXPORTED)
        } else {
            registerReceiver(usbReceiver, filter)
        }

        btnToggleRx.setOnClickListener {
            if (isRxRunning) {
                stopHackrf()
            } else {
                connectAndStart()
            }
        }
    }

    private fun setupMap() {
        mapView.setTileSource(TileSourceFactory.MAPNIK)
        mapView.setMultiTouchControls(true)
        mapView.controller.setZoom(16.0)
        mapView.controller.setCenter(GeoPoint(demodulator.refLat, demodulator.refLon))

        collarTrack = Polyline().apply {
            outlinePaint.color = Color.parseColor("#EF4444")
            outlinePaint.strokeWidth = 6f
        }
        mapView.overlays.add(collarTrack)

        collarMarker = Marker(mapView).apply {
            setAnchor(Marker.ANCHOR_CENTER, Marker.ANCHOR_BOTTOM)
            title = "Collier Garmin"
        }
        mapView.overlays.add(collarMarker)
    }

    private fun requestLocationIfNeeded() {
        val fine = ContextCompat.checkSelfPermission(this, Manifest.permission.ACCESS_FINE_LOCATION)
        val coarse = ContextCompat.checkSelfPermission(this, Manifest.permission.ACCESS_COARSE_LOCATION)
        if (fine == PackageManager.PERMISSION_GRANTED || coarse == PackageManager.PERMISSION_GRANTED) {
            startPhoneLocation()
        } else {
            locationPermLauncher.launch(
                arrayOf(Manifest.permission.ACCESS_FINE_LOCATION, Manifest.permission.ACCESS_COARSE_LOCATION)
            )
        }
    }

    private fun startPhoneLocation() {
        val lm = getSystemService(Context.LOCATION_SERVICE) as LocationManager
        try {
            val last = lm.getLastKnownLocation(LocationManager.GPS_PROVIDER)
                ?: lm.getLastKnownLocation(LocationManager.NETWORK_PROVIDER)
            if (last != null) {
                demodulator.refLat = last.latitude
                demodulator.refLon = last.longitude
                if (!centeredOnFix) {
                    mapView.controller.setCenter(GeoPoint(last.latitude, last.longitude))
                }
            }
            lm.requestLocationUpdates(
                LocationManager.GPS_PROVIDER,
                5000L,
                5f,
                object : LocationListener {
                    override fun onLocationChanged(loc: Location) {
                        demodulator.refLat = loc.latitude
                        demodulator.refLon = loc.longitude
                    }
                    override fun onStatusChanged(provider: String?, status: Int, extras: Bundle?) {}
                }
            )
        } catch (_: SecurityException) {
        }
    }

    private fun findHackrfDevice(): UsbDevice? {
        return usbManager.deviceList.values.firstOrNull { dev ->
            dev.vendorId == HackrfUsb.VENDOR_ID &&
                (dev.productId == HackrfUsb.PRODUCT_ID_ONE || dev.productId == HackrfUsb.PRODUCT_ID_JAWBREAKER)
        }
    }

    private fun connectAndStart() {
        val dev = findHackrfDevice()
        if (dev == null) {
            tvStatus.text = "Aucun HackRF detecte en USB OTG"
            return
        }
        if (usbManager.hasPermission(dev)) {
            startHackrf(dev)
        } else {
            val flags = if (Build.VERSION.SDK_INT >= 31) PendingIntent.FLAG_MUTABLE else 0
            val pi = PendingIntent.getBroadcast(this, 0, Intent(ACTION_USB_PERMISSION), flags)
            usbManager.requestPermission(dev, pi)
            tvStatus.text = "Demande permission USB..."
        }
    }

    private fun startHackrf(dev: UsbDevice) {
        val driver = HackrfUsb(usbManager, dev)
        if (!driver.openAndConfigure(freqHz = 162_150_000L, sampleRateHz = 2_000_000, lnaGain = 16, vgaGain = 16)) {
            tvStatus.text = "Echec ouverture HackRF USB"
            return
        }
        hackrf = driver
        isRxRunning = true
        btnToggleRx.text = "Stop RX"
        tvStatus.text = "HackRF RX actif (162.250 MHz)"

        driver.startRx(
            onSamples = { buf, len ->
                demodulator.feed(buf, len) { fix ->
                    mainHandler.post { onCollarFix(fix) }
                }
            },
            onError = { err ->
                mainHandler.post {
                    tvStatus.text = "Erreur: $err"
                    stopHackrf()
                }
            }
        )
    }

    private fun stopHackrf() {
        isRxRunning = false
        hackrf?.stopAndClose()
        hackrf = null
        btnToggleRx.text = "Demarrer RX (HackRF USB)"
        tvStatus.text = "HackRF: arrete"
    }

    private fun onCollarFix(fix: CollarFix) {
        val pt = GeoPoint(fix.lat, fix.lon)
        trackPoints.add(pt)
        if (trackPoints.size > 500) trackPoints.removeAt(0)

        collarTrack?.setPoints(trackPoints)
        collarMarker?.position = pt
        collarMarker?.snippet = "%.6f, %.6f".format(fix.lat, fix.lon)

        if (!centeredOnFix) {
            mapView.controller.animateTo(pt)
            centeredOnFix = true
        }
        mapView.invalidate()

        val ts = timeFmt.format(Date())
        tvTelemetry.text = "[$ts] %.6f, %.6f | %s".format(fix.lat, fix.lon, fix.hexPayload)
    }

    override fun onResume() {
        super.onResume()
        mapView.onResume()
    }

    override fun onPause() {
        super.onPause()
        mapView.onPause()
    }

    override fun onDestroy() {
        super.onDestroy()
        stopHackrf()
        unregisterReceiver(usbReceiver)
    }
}
