package my.assistant;

import android.app.NotificationManager;
import android.content.*;
import android.net.Uri;
import android.os.*;
import android.provider.Settings;
import android.util.AtomicFile;
import java.io.*;
import java.util.*;
import my.assistant.logic.Api;
import my.assistant.logic.Json;

/** What the app needs from the phone: its saved file, other apps, and permissions. */
final class Phone implements Api.Host {
    private static Api api;
    private final Context app;
    private final AtomicFile file;

    private Phone(Context c) {
        app = c.getApplicationContext();
        file = new AtomicFile(new File(app.getFilesDir(), "assistant_data.json"));
    }

    static synchronized Api api(Context c) {
        if (api == null) api = new Api(new Phone(c));
        return api;
    }

    public String load() {
        try { return new String(file.readFully(), "UTF-8"); } catch (IOException e) { return null; }
    }

    public void save(String text) {
        FileOutputStream out = null;
        try {
            out = file.startWrite();
            out.write(text.getBytes("UTF-8"));
            file.finishWrite(out);
        } catch (IOException e) {
            if (out != null) file.failWrite(out);
            throw new IllegalStateException("The phone could not save. Its storage may be full.", e);
        }
    }

    public void damaged(String text) {
        try (FileOutputStream out = new FileOutputStream(new File(app.getFilesDir(), "damaged-" + System.currentTimeMillis() + ".json"))) {
            out.write(text.getBytes("UTF-8"));
        } catch (IOException e) {
            // nothing more can be done, and reminders must still work
        }
    }

    public void planAgain() {
        Reminders.plan(app);
        DailyCheck.plan(app);
    }

    public Map<String, Object> status() {
        return Json.map("notify", app.getSystemService(NotificationManager.class).areNotificationsEnabled(),
                "battery", app.getSystemService(PowerManager.class).isIgnoringBatteryOptimizations(app.getPackageName()));
    }

    public String act(String what, String text, String subject) {
        Intent i;
        switch (what) {
            case "open":
                if (!text.startsWith("https://") && !text.startsWith("http://")) return "That is not a web address.";
                i = new Intent(Intent.ACTION_VIEW, Uri.parse(text));
                break;
            case "copy":
                new Handler(Looper.getMainLooper()).post(() ->
                        app.getSystemService(ClipboardManager.class).setPrimaryClip(ClipData.newPlainText("Message", text)));
                return "Copied.";
            case "email":
                i = new Intent(Intent.ACTION_SENDTO, Uri.parse("mailto:?subject=" + Uri.encode(subject) + "&body=" + Uri.encode(text)));
                break;
            case "claude":
                if (start(send(text).setPackage("com.anthropic.claude"))) return null;
                return start(Intent.createChooser(send(text), "Send to")) ? "The Claude app could not be opened, so choose where to send it." : "Nothing could be opened.";
            case "share": i = Intent.createChooser(send(text), "Send to"); break;
            case "notify": i = new Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS).putExtra(Settings.EXTRA_APP_PACKAGE, app.getPackageName()); break;
            case "battery": i = new Intent(Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS); break;
            case "sound":
                Reminders.channels(app);
                i = new Intent(Settings.ACTION_CHANNEL_NOTIFICATION_SETTINGS).putExtra(Settings.EXTRA_APP_PACKAGE, app.getPackageName())
                        .putExtra(Settings.EXTRA_CHANNEL_ID, Reminders.TASKS);
                break;
            default: return "Unknown request.";
        }
        return start(i) ? null : "No app on this phone can open that.";
    }

    private static Intent send(String text) { return new Intent(Intent.ACTION_SEND).setType("text/plain").putExtra(Intent.EXTRA_TEXT, text); }

    private boolean start(Intent i) {
        try {
            app.startActivity(i.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
            return true;
        } catch (ActivityNotFoundException | SecurityException e) {
            return false;
        }
    }
}
