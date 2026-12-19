package cn.digitalhuman.reader;

import android.app.Activity;
import android.content.Intent;
import android.net.Uri;
import android.os.Bundle;
import android.webkit.CookieManager;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceError;
import android.webkit.WebResourceResponse;
import java.net.URL;
import javax.net.ssl.HttpsURLConnection;
import java.io.ByteArrayInputStream;
import java.io.FilterInputStream;
import java.nio.charset.StandardCharsets;
import java.io.InputStream;
import java.io.IOException;
import java.util.HashMap;
import java.util.Map;
import java.util.List;
import java.util.Locale;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.LinearLayout;
import android.widget.TextView;

/** Only the site's own mobile page, loaded by Android System WebView. No JavaScript bridge. */
public final class ReaderActivity extends Activity {
    private WebView web;
    private TextView address;
    private volatile String origin;
    private volatile int generation;
    private boolean failed;

    private static boolean allowed(Uri url) {
        if (url == null || !"https".equals(url.getScheme()) || url.getEncodedAuthority() == null
                || !url.getEncodedAuthority().equals(url.getHost()) || url.getEncodedPath() == null) return false;
        String path = url.getEncodedPath();
        switch (url.getHost()) {
            case "im.qq.com": return path.equals("/mobileqq/");
            case "zhuanlan.zhihu.com": return path.matches("/p/[0-9]{4,22}/?");
            case "m.bilibili.com": case "www.bilibili.com": return path.matches("/video/BV[a-zA-Z0-9]{10}/?");
            case "www.douyin.com": return path.matches("/(video|note|shipin)/[0-9]{14,21}/?");
            case "www.iesdouyin.com": return path.matches("/share/(video|note)/[0-9]{14,21}/?");
            case "www.news.cn": return path.matches("/([a-zA-Z0-9_-]+/){0,4}[0-9]{8}/[a-f0-9]{32}/c\\.html");
            case "www.thepaper.cn": case "m.thepaper.cn":
                return path.matches("/newsDetail_forward_[0-9]{6,12}");
            case "www.kepuchina.cn": return path.equals("/article/articleinfo") &&
                String.valueOf(url.getEncodedQuery()).matches("ar_id=[0-9]{1,12}");
            default: return false;
        }
    }
    private static boolean canonical(Uri url) {
        return allowed(url) && url.getFragment()==null &&
                (url.getEncodedQuery()==null || "www.kepuchina.cn".equals(url.getHost()));
    }

    // On this AVD Chromium's connection to im.qq.com can be reset even
    // when Android's own TLS stack loads the very same document. Keep the
    // URL, JavaScript origin and site response headers. No custom trust,
    // JS bridge, cookies, credentials or arbitrary proxy destinations.
    private static WebResourceResponse publicResource(WebResourceRequest req,boolean recovering) {
        Uri uri=req.getUrl();
        if (!"GET".equals(req.getMethod()) || !"https".equals(uri.getScheme())
                || uri.getHost()==null || !uri.getHost().equals(uri.getEncodedAuthority())) return null;
        boolean page=req.isForMainFrame();
        String host=uri.getHost(), path=uri.getEncodedPath();
        if (page) {
            if (recovering ? !canonical(uri) : !"https://im.qq.com/mobileqq/".equals(uri.toString())) return null;
        } else if (path==null || path.contains("..") || !path.matches("/[A-Za-z0-9_./-]+")
                || !(("qq-web.cdn-go.cn".equals(host) && path.startsWith("/im.qq.com/"))
                || ("static-res.qq.com".equals(host) && path.startsWith("/static-res/imqq/")))) return null;
        HttpsURLConnection http=null;
        try {
            http=(HttpsURLConnection)new URL(uri.toString()).openConnection();
            http.setInstanceFollowRedirects(false);
            http.setConnectTimeout(4200);
            http.setReadTimeout(5800);
            http.setUseCaches(false);
            http.setRequestProperty("Accept-Encoding","identity");
            String ua=req.getRequestHeaders().get("User-Agent");
            if (ua!=null) http.setRequestProperty("User-Agent",ua);
            if (!page) http.setRequestProperty("Origin","https://im.qq.com");
            int status=http.getResponseCode();
            if (recovering && status>=400 && status<=599) {
                // Keep the actual failure code. No login page, challenge text or
                // additional request is needed in the public reading surface.
                String reason=status==403 ? "站点拒绝了这次访问" : status==404 ? "原页面不存在" :
                        status==429 ? "访问过于频繁" : "站点没有提供这一页";
                String message="页面未载入 · HTTP "+status+"\n\n"+reason+"。\n安卓未读到这篇正文。";
                return new WebResourceResponse("text/plain","UTF-8",status,"HTTP error",
                        java.util.Collections.singletonMap("Cache-Control","no-store"),
                        new ByteArrayInputStream(message.getBytes(StandardCharsets.UTF_8)));
            }
            if (status!=200 || http.getContentType()==null
                    || http.getHeaderField("Content-Disposition")!=null) return null;
            String mime=http.getContentType().split(";")[0].trim().toLowerCase(Locale.ROOT);
            if (page ? !"text/html".equals(mime) :
                    !mime.matches("text/css|(?:application|text)/javascript|application/json|image/(?:png|jpeg|webp|svg\\+xml|gif|avif|x-icon)|font/(?:ttf|woff2?)")) return null;
            Map<String,String> headers=new HashMap<>();
            for (Map.Entry<String,List<String>> h : http.getHeaderFields().entrySet()) {
                String name=h.getKey();
                if (name==null || h.getValue().isEmpty() || name.toLowerCase(Locale.ROOT).matches(
                        "connection|set-cookie2?|content-type|content-length|content-encoding|transfer-encoding|keep-alive")) continue;
                headers.put(name,String.join(", ",h.getValue()));
            }
            HttpsURLConnection source=http;
            InputStream data=new FilterInputStream(source.getInputStream()) {
                @Override public void close() throws IOException {
                    try { super.close(); } finally { source.disconnect(); }
                }
            };
            String encoding=mime.startsWith("text/") || mime.startsWith("application/") ? "UTF-8" : null;
            WebResourceResponse response=new WebResourceResponse(mime,encoding,200,"OK",headers,data);
            http=null;
            return response;
        } catch (IOException|IllegalArgumentException error) {
            // Chromium can still attempt its standard HTTPS load.
            return null;
        } finally {
            if (http!=null) http.disconnect();
        }
    }
    private void visit(Intent intent) {
        Uri target=intent.getData();
        if (!canonical(target)) {
            finish();
            return;
        }
        load(target,false);
    }
    private void load(Uri target,boolean recovering) {
        web.stopLoading();
        origin=target.getHost();
        failed=false;
        web.setWebViewClient(new ReaderClient(++generation,target,recovering));
        address.setText("正在读取    "+origin+(recovering ? " · 重新连接" : ""));
        web.loadUrl(target.toString());
    }
    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        LinearLayout column=new LinearLayout(this);
        column.setOrientation(LinearLayout.VERTICAL);
        address=new TextView(this);
        int pad=(int)(10*getResources().getDisplayMetrics().density);
        address.setPadding(pad,pad,pad,pad);
        address.setTextColor(0xffc3e3dc);
        address.setBackgroundColor(0xff1a2c33);
        address.setTextSize(13);
        column.addView(address,-1,-2);
        web=new WebView(this);
        column.addView(web,new LinearLayout.LayoutParams(-1,0,1));
        setContentView(column);
        WebSettings prefs=web.getSettings();
        prefs.setAllowFileAccess(false);
        prefs.setAllowContentAccess(false);
        prefs.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        prefs.setJavaScriptCanOpenWindowsAutomatically(false);
        prefs.setGeolocationEnabled(false);
        prefs.setMediaPlaybackRequiresUserGesture(true);
        prefs.setJavaScriptEnabled(true);
        prefs.setCacheMode(WebSettings.LOAD_NO_CACHE);
        CookieManager.getInstance().setAcceptThirdPartyCookies(web,false);
        web.setDownloadListener((url,agent,disposition,type,size)->{});
        visit(getIntent());
    }
    private final class ReaderClient extends WebViewClient {
        private final int visit;
        private final Uri target;
        private final boolean recovering;
        ReaderClient(int visit,Uri target,boolean recovering) {
            this.visit=visit;
            this.target=target;
            this.recovering=recovering;
        }

        @Override public boolean shouldOverrideUrlLoading(WebView view,WebResourceRequest req) {
            return visit!=generation || !canonical(req.getUrl()) || !origin.equals(req.getUrl().getHost());
        }
        @Override public WebResourceResponse shouldInterceptRequest(WebView view,WebResourceRequest req) {
            if (visit!=generation) return null;
            if ("im.qq.com".equals(origin)) return publicResource(req,false);
            if (recovering && req.isForMainFrame() && target.equals(req.getUrl()))
                return publicResource(req,true);
            return null;
        }
        @Override public void onPageFinished(WebView view,String url) {
            if (visit==generation && !failed && allowed(Uri.parse(url)) && origin.equals(Uri.parse(url).getHost())) {
                address.setText("公开网页    "+origin);
            }
        }
        private void fail(WebResourceRequest req,String reason) {
            if (visit==generation && req.isForMainFrame()) {
                failed=true;
                address.setText("页面未载入    "+origin+" · "+reason);
            }
        }
        @Override public void onReceivedError(WebView view,WebResourceRequest req,WebResourceError error) {
            String why=String.valueOf(error.getDescription());
            // Only retry the original, allow-listed document on a connection
            // reset. Never retry an HTTP refusal, redirects or subresources.
            if (visit==generation && !failed && !recovering && req.isForMainFrame() &&
                    why.contains("ERR_CONNECTION_RESET") && "GET".equals(req.getMethod()) &&
                    !"im.qq.com".equals(origin) && target.equals(req.getUrl()) && canonical(target)) {
                failed=true;
                view.post(()->{
                    if (visit==generation && !isFinishing() && !isDestroyed()) load(target,true);
                });
                return;
            }
            fail(req,why.contains("ERR_CONNECTION_RESET") ? "连接被重置" :
                    error.getErrorCode()==ERROR_TIMEOUT ? "等待超时" :
                    error.getErrorCode()==ERROR_HOST_LOOKUP ? "域名解析失败" : "网络错误 "+error.getErrorCode());
        }
        @Override public void onReceivedHttpError(WebView view,WebResourceRequest req,WebResourceResponse response) {
            fail(req,"HTTP "+response.getStatusCode());
        }
    }
    @Override public void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        visit(intent);
    }
    @Override protected void onPause() { web.onPause();super.onPause(); }
    @Override protected void onResume() { super.onResume();web.onResume(); }
    @Override protected void onDestroy() { generation++;web.destroy();super.onDestroy(); }
}
