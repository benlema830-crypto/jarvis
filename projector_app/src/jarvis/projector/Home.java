package jarvis.projector;

import android.content.Intent;
import android.content.pm.PackageManager;
import android.content.pm.ResolveInfo;
import android.graphics.Bitmap;
import android.graphics.Canvas;
import android.graphics.drawable.Drawable;
import android.net.Uri;
import android.provider.Settings;
import android.util.Base64;
import android.util.Log;
import android.view.KeyEvent;
import android.webkit.JavascriptInterface;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.BufferedReader;
import java.io.ByteArrayOutputStream;
import java.io.FileReader;
import java.io.FileWriter;
import java.io.IOException;
import java.util.HashSet;
import java.util.List;
import java.util.Set;

/**
 * The projector's home screen, Jarvis's instead of Dangbei's (asked for 2026-12-05: "I want to further customize
 * the projector now that we are in developer mode").
 *
 * It is the page "home" (projector_app/assets/home.html) in the same web view as Show, plus the few things a page
 * can't do alone, which the page reaches as window.Jarvis: the apps on the projector and starting one, the PC's
 * picture, another of Jarvis's pages, the projector's settings, and its light.
 *
 * The remote's arrows and OK don't reach a web page dependably in this old web view, so they are caught here and
 * handed to the page's key(name). With the light put out from here, the next button of the remote lights it again.
 */
public class Home extends Show {
    /** HDMI 1, where the PC's cable goes: the same input projector.py switches to (PC_INPUT there). */
    static final String PC_INPUT = "com.mediatek.tvinput/.hdmi.HDMIInputService/HW5";
    /** The projector's light source: 1 lit, 0 off (LIGHT in projector.py). */
    static final String LIGHT = "/sys/class/projector/led_onoff";

    @Override void ready() {
        web.addJavascriptInterface(new Bridge(), "Jarvis");
    }

    @Override void open(Intent intent) {
        web.loadUrl("https://" + HOST + "/home");
    }

    @Override protected void onNewIntent(Intent intent) {
        setIntent(intent);              // the Home button while already here: stay, don't load the page again
        if (dark()) light(true);
        web.evaluateJavascript("typeof home === 'function' && home()", null);
    }

    @Override protected void onResume() {
        super.onResume();
        web.evaluateJavascript("typeof refresh === 'function' && refresh()", null);
    }

    @Override public boolean dispatchKeyEvent(KeyEvent event) {
        String name = name(event.getKeyCode());
        if (event.getAction() == KeyEvent.ACTION_DOWN && event.getRepeatCount() == 0 && dark()) {
            light(true);                // the first button after "dark" only brings the light back
            return true;
        }
        if (name == null) return super.dispatchKeyEvent(event);
        if (event.getAction() == KeyEvent.ACTION_DOWN) {
            web.evaluateJavascript("typeof key === 'function' && key('" + name + "')", null);
        }
        return true;
    }

    static String name(int code) {
        switch (code) {
            case KeyEvent.KEYCODE_DPAD_LEFT: return "left";
            case KeyEvent.KEYCODE_DPAD_RIGHT: return "right";
            case KeyEvent.KEYCODE_DPAD_UP: return "up";
            case KeyEvent.KEYCODE_DPAD_DOWN: return "down";
            case KeyEvent.KEYCODE_DPAD_CENTER: case KeyEvent.KEYCODE_ENTER: case KeyEvent.KEYCODE_NUMPAD_ENTER: return "ok";
            case KeyEvent.KEYCODE_BACK: return "back";
            default: return null;
        }
    }

    /** The light is out, by this screen's tile or by Jarvis from the PC. */
    boolean dark() {
        try (BufferedReader node = new BufferedReader(new FileReader(LIGHT))) {
            return "0".equals(String.valueOf(node.readLine()).trim());
        } catch (IOException error) {
            return false;
        }
    }

    /** The light on or off. False when the projector would not take it. */
    boolean light(boolean on) {
        try (FileWriter node = new FileWriter(LIGHT)) {
            node.write(on ? "1" : "0");
        } catch (IOException error) {
            Log.w("JarvisPage", "the light could not be switched: " + error);
            return false;
        }
        return true;
    }

    void start(Intent intent) {
        try {
            startActivity(intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
        } catch (RuntimeException error) {
            Log.w("JarvisPage", "could not start " + intent + ": " + error);
        }
    }

    /** What the home page may ask for. Each call arrives on a thread of the web view's, not the screen's. */
    class Bridge {
        /** The apps the remote can start, as JSON: [{"name", "package", "picture": a PNG as a data: address}]. */
        @JavascriptInterface public String apps() {
            PackageManager all = getPackageManager();
            JSONArray found = new JSONArray();
            Set<String> seen = new HashSet<>();
            seen.add(getPackageName());
            for (String category : new String[] {Intent.CATEGORY_LEANBACK_LAUNCHER, Intent.CATEGORY_LAUNCHER}) {
                List<ResolveInfo> apps = all.queryIntentActivities(new Intent(Intent.ACTION_MAIN).addCategory(category), 0);
                for (ResolveInfo app : apps) {
                    String name = app.activityInfo.packageName;
                    if (!seen.add(name)) continue;
                    try {
                        Drawable banner = app.activityInfo.loadBanner(all);
                        JSONObject one = new JSONObject();
                        one.put("name", String.valueOf(app.loadLabel(all)));
                        one.put("package", name);
                        one.put("wide", banner != null);
                        one.put("picture", png(banner != null ? banner : app.loadIcon(all), banner != null ? 320 : 144,
                                banner != null ? 180 : 144));
                        found.put(one);
                    } catch (JSONException | RuntimeException error) {
                        Log.w("JarvisPage", "could not list " + name + ": " + error);
                    }
                }
            }
            return found.toString();
        }

        @JavascriptInterface public void launch(String name) {
            PackageManager all = getPackageManager();
            Intent intent = all.getLeanbackLaunchIntentForPackage(name);
            if (intent == null) intent = all.getLaunchIntentForPackage(name);
            if (intent != null) start(intent);
        }

        @JavascriptInterface public void pc() {
            start(new Intent(Intent.ACTION_VIEW,
                    Uri.parse("content://android.media.tv/passthrough/" + Uri.encode(PC_INPUT))));
        }

        @JavascriptInterface public void page(String name) {
            start(new Intent(Home.this, Show.class).putExtra("page", name));
        }

        @JavascriptInterface public void settings() {
            start(new Intent(Settings.ACTION_SETTINGS));
        }

        /** The light out until the next button of the remote. False when it could not be put out. */
        @JavascriptInterface public boolean dark() {
            return light(false);
        }
    }

    static String png(Drawable drawing, int width, int height) {
        Bitmap bitmap = Bitmap.createBitmap(width, height, Bitmap.Config.ARGB_8888);
        drawing.setBounds(0, 0, width, height);
        drawing.draw(new Canvas(bitmap));
        ByteArrayOutputStream bytes = new ByteArrayOutputStream();
        bitmap.compress(Bitmap.CompressFormat.PNG, 100, bytes);
        bitmap.recycle();
        return "data:image/png;base64," + Base64.encodeToString(bytes.toByteArray(), Base64.NO_WRAP);
    }
}
