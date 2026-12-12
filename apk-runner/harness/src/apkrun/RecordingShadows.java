package apkrun;

import android.bluetooth.BluetoothAdapter;
import android.bluetooth.BluetoothDevice;
import android.bluetooth.BluetoothManager;
import android.hardware.Sensor;
import android.hardware.SensorManager;
import android.hardware.camera2.CameraCharacteristics;
import android.hardware.camera2.CameraManager;
import android.location.Criteria;
import android.location.Location;
import android.location.LocationListener;
import android.location.LocationManager;
import android.net.ConnectivityManager;
import android.net.Network;
import android.net.NetworkCapabilities;
import android.net.NetworkInfo;
import android.net.NetworkRequest;
import android.net.wifi.ScanResult;
import android.net.wifi.WifiInfo;
import android.net.wifi.WifiManager;
import android.os.CancellationSignal;
import android.telephony.TelephonyManager;

import org.robolectric.annotation.Implementation;
import org.robolectric.annotation.Implements;
import org.robolectric.shadows.ShadowBluetoothAdapter;
import org.robolectric.shadows.ShadowBluetoothManager;
import org.robolectric.shadows.ShadowCameraManager;
import org.robolectric.shadows.ShadowConnectivityManager;
import org.robolectric.shadows.ShadowLocationManager;
import org.robolectric.shadows.ShadowSensorManager;
import org.robolectric.shadows.ShadowTelephonyManager;
import org.robolectric.shadows.ShadowWifiManager;

import java.util.List;
import java.util.Set;
import java.util.concurrent.Executor;
import java.util.function.Consumer;

/**
 * Services whose answers come from Robolectric's own shadows (a made-up SIM, network, location, Bluetooth adapter,
 * sensors, cameras). Each class extends Robolectric's shadow, records that the APP called the method, and returns
 * exactly super's answer: what the app gets does not change. The calls go into Harness.FAKE_CALLS ("telephony.getSimState"),
 * or into Harness.SCENARIO_CALLS when a sim_telephony / sim_network step of the scenario set that answer.
 *
 * Only calls the app's code makes directly count (see fromApp): not the framework's own (Linkify reading the SIM country
 * for a TextView's autoLink), not apkrun's. A call made inside another recorded call (BluetoothManager.getAdapter ->
 * BluetoothAdapter.getDefaultAdapter) is listed once, as the outer one.
 *
 * Each @Implementation carries the parent's minSdk/maxSdk (checked against shadows-framework-4.16.1 with javap and
 * reflection): Robolectric then uses an override only on the API levels where its parent applies, and a method the
 * framework does not have on an API level (getCurrentLocation before 30) is simply never called there.
 * Off with APKRUN_NO_SHADOW_RECORDING=1 (the classes stay registered and still return super's answer).
 */
public class RecordingShadows {

    static final Class<?>[] ALL = {
            Telephony.class, Connectivity.class, Wifi.class, LocationMgr.class,
            Bluetooth.class, BluetoothMgr.class, Sensors.class, Camera.class,
    };

    private static final boolean OFF = System.getenv("APKRUN_NO_SHADOW_RECORDING") != null;
    private static final ThreadLocal<int[]> DEPTH = ThreadLocal.withInitial(() -> new int[1]);

    /** frames between the app's call and this class: the JDK's reflection/method handles, Robolectric, this class, and
     *  the service classes themselves (their instrumented $$robo$$ frames, and a public method of theirs that calls a
     *  shadowed one) */
    private static final String[] PLUMBING = {
            "java.lang.Thread", "java.lang.invoke.", "java.lang.reflect.", "jdk.internal.", "org.robolectric.", "apkrun.RecordingShadows",
    };
    private static final java.util.Set<String> SERVICES = new java.util.HashSet<>(java.util.Arrays.asList(
            "android.telephony.TelephonyManager", "android.net.ConnectivityManager", "android.net.wifi.WifiManager",
            "android.location.LocationManager", "android.bluetooth.BluetoothAdapter", "android.bluetooth.BluetoothManager",
            "android.hardware.SensorManager", "android.hardware.SystemSensorManager", "android.hardware.camera2.CameraManager"));
    /** a direct caller in one of these is the framework or the runtime, not the app */
    private static final String[] PLATFORM = {
            "android.", "com.android.", "java.", "javax.", "jdk.", "sun.", "dalvik.", "libcore.", "org.robolectric.",
            "org.apache.harmony.", "com.google.android.collect.", "com.google.android.util.", "apkrun.", "org.junit.", "junit.",
    };

    /** true when the service method was called DIRECTLY by app code (or a library the app bundles: androidx, kotlin, Play
     *  services client code). A call the framework makes, on its own or on the app's behalf (Linkify asks the SIM country
     *  to find phone numbers in a TextView with autoLink), and a call by apkrun itself, are not the app reading the answer. */
    static boolean fromApp() {
        for (StackTraceElement f : Thread.currentThread().getStackTrace()) {
            String c = f.getClassName();
            if (SERVICES.contains(c)) continue;
            boolean plumbing = false;
            for (String p : PLUMBING) if (c.startsWith(p)) { plumbing = true; break; }
            if (plumbing) continue;
            for (String p : PLATFORM) if (c.startsWith(p)) return false;
            return true;
        }
        return false;
    }

    interface Call<T> { T get() throws Exception; }
    interface Run { void run() throws Exception; }

    static <T> T rec(String key, Call<T> c) {
        int[] d = DEPTH.get();
        try {
            if (d[0]++ == 0 && !OFF && fromApp()) Harness.shadowCall(key);
            return c.get();
        } catch (Exception e) {
            throw Harness.<RuntimeException>sneaky(e);
        } finally {
            d[0]--;
        }
    }

    static void recVoid(String key, Run r) {
        rec(key, () -> { r.run(); return null; });
    }

    // ---------------------------------------------------------------- telephony: operator, SIM, number, network type

    @Implements(TelephonyManager.class)
    public static class Telephony extends ShadowTelephonyManager {
        @Implementation @Override protected String getNetworkOperatorName() { return rec("telephony.getNetworkOperatorName", super::getNetworkOperatorName); }
        @Implementation @Override protected String getNetworkOperator() { return rec("telephony.getNetworkOperator", super::getNetworkOperator); }
        @Implementation @Override protected String getNetworkCountryIso() { return rec("telephony.getNetworkCountryIso", super::getNetworkCountryIso); }
        @Implementation @Override protected String getSimOperator() { return rec("telephony.getSimOperator", super::getSimOperator); }
        @Implementation @Override protected String getSimOperatorName() { return rec("telephony.getSimOperatorName", super::getSimOperatorName); }
        @Implementation @Override protected String getSimCountryIso() { return rec("telephony.getSimCountryIso", super::getSimCountryIso); }
        @Implementation @Override protected int getSimState() { return rec("telephony.getSimState", super::getSimState); }
        @Implementation @Override protected String getLine1Number() { return rec("telephony.getLine1Number", super::getLine1Number); }
        @Implementation @Override protected int getNetworkType() { return rec("telephony.getNetworkType", super::getNetworkType); }
        @Implementation(minSdk = 24) @Override protected int getDataNetworkType() { return rec("telephony.getDataNetworkType", super::getDataNetworkType); }
        @Implementation @Override protected int getPhoneType() { return rec("telephony.getPhoneType", super::getPhoneType); }
        @Implementation @Override protected int getCallState() { return rec("telephony.getCallState", super::getCallState); }
        @Implementation @Override protected boolean isNetworkRoaming() { return rec("telephony.isNetworkRoaming", super::isNetworkRoaming); }
    }

    // ---------------------------------------------------------------- connectivity: is there a network, what kind

    @Implements(ConnectivityManager.class)
    public static class Connectivity extends ShadowConnectivityManager {
        @Implementation @Override protected NetworkInfo getActiveNetworkInfo() { return rec("connectivity.getActiveNetworkInfo", super::getActiveNetworkInfo); }
        @Implementation(minSdk = 23) @Override protected Network getActiveNetwork() { return rec("connectivity.getActiveNetwork", super::getActiveNetwork); }
        @Implementation @Override protected NetworkCapabilities getNetworkCapabilities(Network n) { return rec("connectivity.getNetworkCapabilities", () -> super.getNetworkCapabilities(n)); }
        @Implementation @Override protected NetworkInfo getNetworkInfo(int type) { return rec("connectivity.getNetworkInfo", () -> super.getNetworkInfo(type)); }
        @Implementation @Override protected Network[] getAllNetworks() { return rec("connectivity.getAllNetworks", super::getAllNetworks); }
        @Implementation @Override protected boolean isActiveNetworkMetered() { return rec("connectivity.isActiveNetworkMetered", super::isActiveNetworkMetered); }
        @Implementation(minSdk = 24) @Override protected void registerDefaultNetworkCallback(ConnectivityManager.NetworkCallback cb) {
            recVoid("connectivity.registerDefaultNetworkCallback", () -> super.registerDefaultNetworkCallback(cb));
        }
        @Implementation @Override protected void registerNetworkCallback(NetworkRequest req, ConnectivityManager.NetworkCallback cb) {
            recVoid("connectivity.registerNetworkCallback", () -> super.registerNetworkCallback(req, cb));
        }
    }

    // ---------------------------------------------------------------- wifi

    @Implements(WifiManager.class)
    public static class Wifi extends ShadowWifiManager {
        @Implementation @Override protected boolean isWifiEnabled() { return rec("wifi.isWifiEnabled", super::isWifiEnabled); }
        @Implementation @Override protected int getWifiState() { return rec("wifi.getWifiState", super::getWifiState); }
        @Implementation @Override protected WifiInfo getConnectionInfo() { return rec("wifi.getConnectionInfo", super::getConnectionInfo); }
        @Implementation @Override protected List<ScanResult> getScanResults() { return rec("wifi.getScanResults", super::getScanResults); }
    }

    // ---------------------------------------------------------------- location: where is the device

    @Implements(LocationManager.class)
    public static class LocationMgr extends ShadowLocationManager {
        @Implementation @Override protected Location getLastKnownLocation(String provider) { return rec("location.getLastKnownLocation", () -> super.getLastKnownLocation(provider)); }
        @Implementation @Override protected boolean isProviderEnabled(String provider) { return rec("location.isProviderEnabled", () -> super.isProviderEnabled(provider)); }
        @Implementation @Override protected List<String> getProviders(boolean enabledOnly) { return rec("location.getProviders", () -> super.getProviders(enabledOnly)); }
        @Implementation(minSdk = 28) @Override protected boolean isLocationEnabled() { return rec("location.isLocationEnabled", super::isLocationEnabled); }
        @Implementation @Override protected String getBestProvider(Criteria criteria, boolean enabledOnly) { return rec("location.getBestProvider", () -> super.getBestProvider(criteria, enabledOnly)); }
        @Implementation @Override protected void requestLocationUpdates(String provider, long minTime, float minDistance, LocationListener l) {
            recVoid("location.requestLocationUpdates", () -> super.requestLocationUpdates(provider, minTime, minDistance, l));
        }
        @Implementation(minSdk = 30) @Override protected void getCurrentLocation(String provider, CancellationSignal cancel, Executor ex, Consumer<Location> consumer) {
            recVoid("location.getCurrentLocation", () -> super.getCurrentLocation(provider, cancel, ex, consumer));
        }
    }

    // ---------------------------------------------------------------- bluetooth

    @Implements(BluetoothAdapter.class)
    public static class Bluetooth extends ShadowBluetoothAdapter {
        @Implementation protected static BluetoothAdapter getDefaultAdapter() { return rec("bluetooth.getDefaultAdapter", ShadowBluetoothAdapter::getDefaultAdapter); }
        @Implementation @Override protected boolean isEnabled() { return rec("bluetooth.isEnabled", super::isEnabled); }
        @Implementation @Override protected int getState() { return rec("bluetooth.getState", super::getState); }
        @Implementation @Override protected Set<BluetoothDevice> getBondedDevices() { return rec("bluetooth.getBondedDevices", super::getBondedDevices); }
    }

    @Implements(BluetoothManager.class)
    public static class BluetoothMgr extends ShadowBluetoothManager {
        @Implementation @Override protected BluetoothAdapter getAdapter() { return rec("bluetooth.getAdapter", super::getAdapter); }
    }

    // ---------------------------------------------------------------- sensors and cameras: what does the device have

    @Implements(SensorManager.class)
    public static class Sensors extends ShadowSensorManager {
        @Implementation @Override protected Sensor getDefaultSensor(int type) { return rec("sensor.getDefaultSensor", () -> super.getDefaultSensor(type)); }
        @Implementation @Override public List<Sensor> getSensorList(int type) { return rec("sensor.getSensorList", () -> super.getSensorList(type)); }
    }

    @Implements(CameraManager.class)
    public static class Camera extends ShadowCameraManager {
        @Implementation @Override protected String[] getCameraIdList() { return rec("camera.getCameraIdList", super::getCameraIdList); }
        @Implementation @Override protected CameraCharacteristics getCameraCharacteristics(String id) { return rec("camera.getCameraCharacteristics", () -> super.getCameraCharacteristics(id)); }
    }
}
