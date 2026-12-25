package my.assistant;

import android.Manifest;
import android.annotation.SuppressLint;
import android.app.Activity;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Insets;
import android.os.*;
import android.view.*;
import android.webkit.*;
import android.widget.FrameLayout;
import java.util.concurrent.*;
import my.assistant.logic.Json;

/** The app's window. The screens are the pages in assets. */
public final class Main extends Activity {
    private WebView web;
    private boolean ready;
    private String page;
    private final ExecutorService work = Executors.newCachedThreadPool();

    @SuppressLint("SetJavaScriptEnabled")
    @Override protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        Reminders.channels(this);
        FrameLayout frame = new FrameLayout(this);
        frame.setBackgroundColor(getColor(R.color.page));
        web = new WebView(this);
        web.setBackgroundColor(getColor(R.color.page));
        web.getSettings().setJavaScriptEnabled(true);
        web.setWebViewClient(new WebViewClient() {
            @Override public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest r) { return true; }  // only our own pages, ever
            @Override public void onPageFinished(WebView v, String url) { ready = true; turnTo(page); }
        });
        web.addJavascriptInterface(new Bridge(), "Phone");
        frame.addView(web);
        // Keep clear of the clock, the camera, the phone's own buttons and the keyboard.
        frame.setOnApplyWindowInsetsListener((v, in) -> {
            if (Build.VERSION.SDK_INT >= 30) {
                Insets i = in.getInsets(WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout() | WindowInsets.Type.ime());
                v.setPadding(i.left, i.top, i.right, i.bottom);
            } else {
                v.setPadding(in.getSystemWindowInsetLeft(), in.getSystemWindowInsetTop(), in.getSystemWindowInsetRight(), in.getSystemWindowInsetBottom());
            }
            return in;
        });
        setContentView(frame);
        page = getIntent().getStringExtra("page");
        web.loadUrl("file:///android_asset/index.html");
        if (Build.VERSION.SDK_INT >= 33 && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED)
            requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS}, 1);
    }

    private final class Bridge {
        @JavascriptInterface public void call(int id, String what, String args) {
            work.execute(() -> {
                String reply = Json.write(Json.write(Phone.api(Main.this).ask(what, Json.obj(Json.parse(args)))));
                runOnUiThread(() -> { if (!isDestroyed()) web.evaluateJavascript("app.reply(" + id + "," + reply + ")", null); });
            });
        }
    }

    private void turnTo(String name) {
        page = name;
        if (!ready || name == null) return;
        web.evaluateJavascript("app.open(" + Json.write(name) + ")", null);
        page = null;
    }

    @Override protected void onNewIntent(Intent i) {
        super.onNewIntent(i);
        turnTo(i.getStringExtra("page"));
    }

    private void refresh() { if (ready) web.evaluateJavascript("app.refresh()", null); }

    @Override protected void onResume() {
        super.onResume();
        work.execute(() -> {
            Reminders.check(this);
            DailyCheck.plan(this);
            MailCheck.plan(this);
            runOnUiThread(this::refresh);
        });
    }

    @Override public void onRequestPermissionsResult(int code, String[] names, int[] answers) { refresh(); }

    @SuppressWarnings("deprecation")
    @Override public void onBackPressed() {
        if (!ready) { super.onBackPressed(); return; }
        web.evaluateJavascript("app.back()", stayed -> { if (!"true".equals(stayed)) moveTaskToBack(true); });
    }

    @Override protected void onDestroy() {
        work.shutdown();
        web.destroy();
        super.onDestroy();
    }
}
