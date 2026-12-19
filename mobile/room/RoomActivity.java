package cn.digitalhuman.room;

import android.Manifest;
import android.app.Activity;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.graphics.drawable.GradientDrawable;
import android.net.Uri;
import android.net.http.SslError;
import android.os.Bundle;
import android.view.*;
import android.webkit.*;
import android.widget.*;
import cn.digitalhuman.companion.ScanActivity;
import java.io.ByteArrayInputStream;
import java.util.ArrayList;

/** Android client for the paired room. Never forwards a scanned URL to an arbitrary website. */
public final class RoomActivity extends Activity {
    private static final int SCAN=3, VIDEO=4, WEB=5, FILES=6;
    private final int dark=0xff112326, peach=0xffffceaa, light=0xffe2eee9;
    private WebView web;
    private LinearLayout root,toolbar;
    private TextView description,loading;
    private PermissionRequest prompt;
    private ValueCallback<Uri[]> chooser;
    private boolean active,failed;
    private final Runnable expiryCheck=this::checkExpiry;
    private String origin;

    private int px(int n){return Math.round(n*getResources().getDisplayMetrics().density);}
    private boolean available(){return !BuildInfo.OUTSIDE.isEmpty() && System.currentTimeMillis()<BuildInfo.UNTIL;}
    private boolean valid(Uri url){
        if (url==null || !"https".equals(url.getScheme()) || url.getUserInfo()!=null)return false;
        if(origin.equals(BuildInfo.OUTSIDE) && !available())return false;
        return origin.equals("https://"+url.getEncodedAuthority());
    }
    private boolean trustedPage(){return web.getUrl()!=null && valid(Uri.parse(web.getUrl())) && !failed;}
    private void note(String text){Toast.makeText(this,text,Toast.LENGTH_LONG).show();}
    private TextView label(String body,int sp,int color) {
        TextView v=new TextView(this);
        v.setText(body);v.setTextSize(sp);v.setTextColor(color);v.setGravity(Gravity.CENTER);
        v.setLineSpacing(px(3),1);v.setPadding(px(8),px(10),px(8),px(10));return v;
    }
    private Button action(String title,View.OnClickListener onClick) {
        Button b=new Button(this);b.setText(title);b.setTextSize(15);
        GradientDrawable fill=new GradientDrawable();fill.setColor(peach);fill.setCornerRadius(px(16));
        b.setBackground(fill);b.setTextColor(dark);b.setOnClickListener(onClick);
        b.setMinHeight(px(46));b.setPadding(px(12),0,px(12),0);
        b.setAllCaps(false);
        return b;
    }
    private void scan(){
        if(checkSelfPermission(Manifest.permission.CAMERA)==PackageManager.PERMISSION_GRANTED)
            startActivityForResult(new Intent(this,ScanActivity.class),SCAN);
        else requestPermissions(new String[]{Manifest.permission.CAMERA},VIDEO);
    }
    private void showFailure(String info){
        if(isFinishing()||isDestroyed())return;
        failed=true;loading.setVisibility(View.GONE);web.stopLoading();web.setVisibility(View.GONE);
        toolbar.setVisibility(View.GONE);
        View old=root.findViewWithTag("error");
        if(old!=null)root.removeView(old);
        LinearLayout card=new LinearLayout(this);
        card.setTag("error");card.setOrientation(LinearLayout.VERTICAL);
        card.setGravity(Gravity.CENTER);card.setPadding(px(30),px(12),px(30),px(24));
        card.addView(label("数字人",30,peach));
        card.addView(label(info,16,light));
        Button retry=action("重新连接",v->load());
        card.addView(retry,new LinearLayout.LayoutParams(-1,px(50)));
        TextView again=label("扫描电脑上的配对码",15,peach);
        again.setOnClickListener(v->scan());card.addView(again);
        root.addView(card,new LinearLayout.LayoutParams(-1,-1));
    }
    private void open(String url){
        View old=root.findViewWithTag("error");if(old!=null)root.removeView(old);
        failed=false;
        loading.setVisibility(View.VISIBLE);
        toolbar.setVisibility(View.GONE);web.setVisibility(View.VISIBLE);web.loadUrl(url);
    }
    private void load(){
        if(origin.equals(BuildInfo.OUTSIDE)&&!available()){
            showFailure("临时连接已经到期。请在电脑上检查新的连接方式。");return;
        }
        open(origin+"/");
    }
    private void checkExpiry(){
        if(!origin.equals(BuildInfo.OUTSIDE))return;
        if(!available()){
            web.stopLoading();web.loadUrl("about:blank");
            showFailure("这次临时连接已到期。请在电脑上重新开启手机访问。");
        }else root.postDelayed(expiryCheck,Math.min(60000,Math.max(100,BuildInfo.UNTIL-System.currentTimeMillis())));
    }
    @Override public void onCreate(Bundle state){
        super.onCreate(state);
        origin=BuildInfo.OUTSIDE.isEmpty()?BuildInfo.PRIVATE:BuildInfo.OUTSIDE;
        root=new LinearLayout(this);root.setOrientation(LinearLayout.VERTICAL);
        root.setBackgroundColor(dark);root.setFitsSystemWindows(true);
        toolbar=new LinearLayout(this);toolbar.setGravity(Gravity.CENTER_VERTICAL);
        toolbar.setPadding(px(10),px(5),px(12),px(5));
        description=label("数字人  ·  电脑配对",15,light);
        toolbar.addView(description,new LinearLayout.LayoutParams(0,-2,1));
        toolbar.addView(action("扫码配对",v->scan()));
        toolbar.setVisibility(View.GONE);root.addView(toolbar,new LinearLayout.LayoutParams(-1,-2));
        loading=label("正在连接数字人的画室…",15,light);
        root.addView(loading,new LinearLayout.LayoutParams(-1,-2));
        web=new WebView(this);web.setBackgroundColor(dark);
        root.addView(web,new LinearLayout.LayoutParams(-1,0,1));setContentView(root);
        WebSettings s=web.getSettings();
        s.setJavaScriptEnabled(true);s.setDomStorageEnabled(true);s.setAllowFileAccess(false);
        s.setAllowContentAccess(false);s.setGeolocationEnabled(false);s.setMediaPlaybackRequiresUserGesture(false);
        s.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        s.setJavaScriptCanOpenWindowsAutomatically(false);
        CookieManager.getInstance().setAcceptThirdPartyCookies(web,false);
        web.setWebViewClient(new WebViewClient(){
            @Override public boolean shouldOverrideUrlLoading(WebView view,WebResourceRequest r){
                return !valid(r.getUrl());
            }
            @Override public WebResourceResponse shouldInterceptRequest(WebView v,WebResourceRequest r){
                Uri u=r.getUrl();
                if(valid(u)||"data".equals(u.getScheme())||"blob".equals(u.getScheme()))return null;
                return new WebResourceResponse("text/plain","UTF-8",new ByteArrayInputStream(new byte[0]));
            }
            @Override public void onReceivedSslError(WebView v,SslErrorHandler h,SslError e){
                h.cancel();showFailure("无法核对画室的证书。请确认手机日期、网络和电脑端入口。");
            }
            @Override public void onReceivedError(WebView v,WebResourceRequest r,WebResourceError e){
                if(!r.isForMainFrame()||failed)return;
                showFailure(available()?"临时入口暂时连不上。请检查手机网络和电脑上的画室，网址也可能已经更换。":
                    "请检查 Tailscale 是否已连上电脑所在的私网，以及电脑上的画室是否还在运行。");
            }
            @Override public void onReceivedHttpError(WebView v,WebResourceRequest r,WebResourceResponse e){
                if(r.isForMainFrame())showFailure("画室入口返回 "+e.getStatusCode()+"，请检查电脑上的「我的手机」。");
            }
            @Override public void onPageStarted(WebView v,String url,android.graphics.Bitmap icon){
                toolbar.setVisibility(View.GONE);
            }
            @Override public void onPageCommitVisible(WebView v,String url){
                if(trustedPage())loading.setVisibility(View.GONE);
            }
            @Override public void onPageFinished(WebView v,String url){
                if(!trustedPage())return;
                loading.setVisibility(View.GONE);
                CookieManager.getInstance().flush();
                v.evaluateJavascript("(()=>{const f=document.getElementById('code');if(!f||f.hidden)return false;document.querySelector('details')?.remove();return true})()",
                    flag->{if(trustedPage())toolbar.setVisibility("true".equals(flag)?View.VISIBLE:View.GONE);});
            }
        });
        web.setWebChromeClient(new WebChromeClient(){
            @Override public void onPermissionRequest(PermissionRequest p){
                if(prompt!=null||!active||!trustedPage()||!valid(p.getOrigin())){p.deny();return;}
                ArrayList<String> need=new ArrayList<>();
                for(String r:p.getResources()){
                    String perm;
                    if(PermissionRequest.RESOURCE_AUDIO_CAPTURE.equals(r))perm=Manifest.permission.RECORD_AUDIO;
                    else if(PermissionRequest.RESOURCE_VIDEO_CAPTURE.equals(r))perm=Manifest.permission.CAMERA;
                    else {p.deny();return;}
                    if(checkSelfPermission(perm)!=PackageManager.PERMISSION_GRANTED)need.add(perm);
                }
                if(need.isEmpty()){p.grant(p.getResources());return;}
                prompt=p;requestPermissions(need.toArray(new String[0]),WEB);
            }
            @Override public void onPermissionRequestCanceled(PermissionRequest p){if(prompt==p)prompt=null;}
            @Override public boolean onShowFileChooser(WebView w,ValueCallback<Uri[]> result,FileChooserParams request){
                if(!active||!trustedPage()||chooser!=null)return false;
                Intent picker=new Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE);
                picker.setType("*/*");picker.putExtra(Intent.EXTRA_MIME_TYPES,new String[]{"audio/*","image/*","text/plain","application/pdf"});
                try{chooser=result;startActivityForResult(picker,FILES);return true;}
                catch(Exception e){chooser=null;return false;}
            }
        });
        load();checkExpiry();
    }
    @Override public void onRequestPermissionsResult(int request,String[] permissions,int[] grants){
        super.onRequestPermissionsResult(request,permissions,grants);
        boolean ok=grants.length>0;
        for(int g:grants)ok&=g==PackageManager.PERMISSION_GRANTED;
        if(request==VIDEO){if(ok)scan();else note("也可以输入电脑上的配对码。");}
        if(request==WEB && prompt!=null){
            if(ok&&trustedPage()&&valid(prompt.getOrigin()))prompt.grant(prompt.getResources());else prompt.deny();
            prompt=null;
        }
    }
    @Override protected void onActivityResult(int what,int result,Intent data){
        super.onActivityResult(what,result,data);
        if(what==FILES&&chooser!=null){
            Uri u=result==RESULT_OK&&data!=null?data.getData():null;
            chooser.onReceiveValue(u!=null&&"content".equals(u.getScheme())&&trustedPage()?new Uri[]{u}:null);
            chooser=null;
        }
        if(what==SCAN&&result==RESULT_OK&&data!=null){
            String ticket=data.getStringExtra("pair"),start=origin+"/pair#";
            if(ticket!=null&&ticket.startsWith(start)&&ticket.substring(start.length()).matches("[A-HJ-NP-Z2-9]{20}")&&
                    valid(Uri.parse(ticket)))open(ticket);
            else note("请扫描这台电脑「我的手机」里刚生成的配对二维码。");
        }
    }
    @Override public void onPause(){active=false;CookieManager.getInstance().flush();web.onPause();super.onPause();}
    @Override public void onResume(){super.onResume();active=true;web.onResume();}
    @Override public void onBackPressed(){moveTaskToBack(true);}
    @Override public void onDestroy(){
        root.removeCallbacks(expiryCheck);
        if(chooser!=null)chooser.onReceiveValue(null);
        if(prompt!=null)prompt.deny();
        root.removeView(web);web.destroy();super.onDestroy();
    }
}
