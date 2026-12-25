package io.github.angushushu.celltide;

import android.app.Activity;
import android.net.Uri;
import android.os.Bundle;
import android.webkit.CookieManager;
import android.webkit.WebResourceRequest;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.TextView;
import android.util.Log;
import com.chaquo.python.Python;
import com.chaquo.python.android.AndroidPlatform;
import java.util.UUID;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

public class MainActivity extends Activity {
    private static final ExecutorService BACKEND = Executors.newSingleThreadExecutor();
    private WebView web;
    private boolean started;

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        TextView status = new TextView(this);
        status.setText("正在启动 Cell Tide…");
        setContentView(status);
        String token = UUID.randomUUID().toString();
        BACKEND.execute(() -> {
            try {
                if (!Python.isStarted()) Python.start(new AndroidPlatform(getApplicationContext()));
                int port = Python.getInstance().getModule("mobile_backend").callAttr("start", token).toInt();
                started = true;
                runOnUiThread(() -> {
                    if (!isDestroyed() && !isFinishing()) openGame(port, token);
                });
            } catch (Exception e) {
                Log.e("Cell Tide", "Backend startup failed", e);
                runOnUiThread(() -> status.setText("无法启动 Cell Tide：" + e.getMessage()));
            }
        });
    }

    private void openGame(int port, String token) {
        String url = "http://127.0.0.1:" + port + "/";
        web = new WebView(this);
        web.getSettings().setJavaScriptEnabled(true);
        web.getSettings().setDomStorageEnabled(true);
        web.getSettings().setAllowFileAccess(false);
        web.getSettings().setAllowContentAccess(false);
        web.setWebViewClient(new WebViewClient() {
            @Override public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                Uri target = request.getUrl();
                return !"http".equals(target.getScheme()) || !"127.0.0.1".equals(target.getHost())
                    || target.getPort() != port;
            }
        });
        setContentView(web);
        CookieManager.getInstance().setCookie(url, "celltide_session=" + token + "; Path=/; HttpOnly; SameSite=Strict", ok -> {
            if (Boolean.TRUE.equals(ok) && web != null) web.loadUrl(url);
        });
    }

    @Override public void onBackPressed() {
        if (web != null && web.canGoBack()) web.goBack();
        else super.onBackPressed();
    }

    @Override protected void onDestroy() {
        if (web != null) {
            web.destroy();
            web = null;
        }
        BACKEND.execute(() -> {
            if (started) Python.getInstance().getModule("mobile_backend").callAttr("stop");
        });
        super.onDestroy();
    }
}
