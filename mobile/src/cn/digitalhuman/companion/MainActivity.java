package cn.digitalhuman.companion;

import android.Manifest;
import android.app.*;
import android.content.*;
import android.content.pm.PackageManager;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.media.MediaRecorder;
import android.net.Uri;
import android.os.*;
import android.text.InputFilter;
import android.text.InputType;
import android.view.*;
import android.widget.*;
import org.json.JSONArray;
import org.json.JSONObject;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.text.SimpleDateFormat;
import java.util.*;
import java.util.concurrent.*;

/** A personal, foreground-only handoff surface. It cannot read another app. */
public final class MainActivity extends Activity {
    private static final int CAMERA=17, MIC=18, QR=19;
    private static final int INK=0xff10181b, PAPER=0xff1b292c, MINT=0xff9cd8c9;
    private static final int GOLD=0xffffcba3, TEXT=0xfff3f1e9, DIM=0xffb3c5c6;
    private final ExecutorService worker=Executors.newSingleThreadExecutor();
    private final Handler ui=new Handler(Looper.getMainLooper());
    private final Runnable tick=new Runnable(){public void run(){
        if(!active)return;
        if(link!=null&&!busy&&recorder==null)refresh(false);
        ui.postDelayed(this,7000);
    }};
    private LinearLayout cards;
    private ScrollView scroll;
    private EditText editor;
    private Button connect,send,record,chatTab,momentsTab,disconnect;
    private TextView status,foot,headline;
    private Link link;
    private JSONObject feed;
    private boolean active,busy,refreshing;
    private String section="wechat",previous="",pendingId,unconfirmedText;
    private MediaRecorder recorder;
    private File recording;
    private boolean audioReady;
    private long started;
    private final Runnable limit=()->endRecording(true);

    private int dp(int v){return Math.round(getResources().getDisplayMetrics().density*v);}
    private GradientDrawable bg(int color,int radius){
        GradientDrawable d=new GradientDrawable();
        d.setColor(color);d.setCornerRadius(dp(radius));return d;
    }
    private LinearLayout stack(int axis){
        LinearLayout row=new LinearLayout(this);
        row.setOrientation(axis);row.setGravity(Gravity.CENTER_VERTICAL);return row;
    }
    private TextView words(String text,int size,int color){
        TextView v=new TextView(this);
        v.setTextColor(color);v.setText(text);v.setTextSize(size);
        v.setLineSpacing(dp(2),1.08f);v.setPadding(0,dp(5),0,dp(5));return v;
    }
    private void add(LinearLayout parent,View v,int margin){
        LinearLayout.LayoutParams p=new LinearLayout.LayoutParams(-1,-2);
        p.setMargins(0,dp(margin),0,0);parent.addView(v,p);
    }
    private LinearLayout strip(View... items){
        LinearLayout row=stack(LinearLayout.HORIZONTAL);
        for(int i=0;i<items.length;i++){
            LinearLayout.LayoutParams p=new LinearLayout.LayoutParams(0,-2,1);
            p.leftMargin=i==0?0:dp(9);row.addView(items[i],p);
        }
        return row;
    }
    private Button button(String label,boolean primary,View.OnClickListener click){
        Button b=new Button(this);
        b.setText(label);b.setTextSize(14);b.setMinHeight(dp(45));
        b.setPadding(dp(7),dp(8),dp(7),dp(8));b.setAllCaps(false);
        b.setOnClickListener(click);paint(b,primary);return b;
    }
    private void paint(Button b,boolean chosen){
        b.setBackground(bg(chosen?GOLD:0xff2c3b3e,15));b.setTextColor(chosen?INK:TEXT);
    }

    @Override public void onCreate(Bundle state){
        super.onCreate(state);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        scroll=new ScrollView(this);
        scroll.setFillViewport(true);
        scroll.setOnApplyWindowInsetsListener((v,insets)->{
            v.setPadding(insets.getSystemWindowInsetLeft(),insets.getSystemWindowInsetTop(),
                         insets.getSystemWindowInsetRight(),insets.getSystemWindowInsetBottom());
            return insets;
        });
        LinearLayout page=stack(LinearLayout.VERTICAL);
        page.setGravity(Gravity.TOP);
        page.setPadding(dp(20),dp(20),dp(20),dp(34));scroll.addView(page);
        add(page,words("DIGITALHUMAN     /     专用手机",12,MINT),0);
        TextView name=words("数字人  ·  随身",28,TEXT);
        name.setTypeface(Typeface.create("sans-serif-medium",Typeface.NORMAL));add(page,name,0);
        status=words("正在检查配对…",14,DIM);add(page,status,0);
        connect=button("扫码配对",true,v->scan());
        disconnect=button("清除本机连接",false,v->forget());
        add(page,strip(connect,disconnect),10);
        add(page,words("请确认微信已登录数字人的专用号。只有你主动交给她的内容会送到电脑和云端识别。",13,DIM),9);
        LinearLayout input=stack(LinearLayout.VERTICAL);
        input.setPadding(dp(14),dp(11),dp(14),dp(14));input.setBackground(bg(PAPER,21));
        add(input,words("来自你的消息",16,GOLD),0);
        editor=new EditText(this);
        editor.setMinLines(2);editor.setMaxLines(6);editor.setTextSize(16);editor.setTextColor(TEXT);
        editor.setHint("把你发给数字人的话放在这里…");editor.setHintTextColor(0xff8ba0a2);
        editor.setInputType(InputType.TYPE_CLASS_TEXT|InputType.TYPE_TEXT_FLAG_MULTI_LINE);
        editor.setFilters(new InputFilter[]{new InputFilter.LengthFilter(1200)});
        editor.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_NO);
        editor.setSaveEnabled(false);editor.setGravity(Gravity.TOP);
        add(input,editor,4);
        record=button("录一段语音",false,v->recordButton());
        send=button("交给数字人",true,v->inbox());
        add(input,strip(record,send),10);
        foot=words("语音最长 35 秒，录好后再确认。",12,DIM);add(input,foot,4);
        add(page,input,15);
        chatTab=button("微信私聊",true,v->switchTo("wechat"));
        momentsTab=button("朋友圈",false,v->switchTo("moments"));
        add(page,strip(chatTab,momentsTab),21);
        headline=words("",14,MINT);add(page,headline,7);
        cards=stack(LinearLayout.VERTICAL);add(page,cards,0);
        add(page,button("刷新",false,v->refresh(true)),12);
        add(page,words("此应用不读取微信、通知或通讯录。数字人可以自行起草，是否发送、发给谁和朋友圈可见范围在微信中确认。",12,DIM),12);
        setContentView(scroll);
        receive(getIntent());
        updateButtons();
        job(()->{CardProvider.clearExpired(this);return Link.saved(this);},saved->{
            link=saved;
            if(link!=null)refresh(true);
            else status.setText("在电脑端打开「连接与设置 → 专用手机」");
        });
    }
    @Override public void onNewIntent(Intent intent){
        super.onNewIntent(intent);setIntent(intent);receive(intent);
    }
    private void receive(Intent intent){
        String action=intent.getAction();
        if(!Intent.ACTION_SEND.equals(action)&&!Intent.ACTION_PROCESS_TEXT.equals(action))return;
        if(!"text/plain".equals(intent.getType()))return;
        CharSequence value=intent.getCharSequenceExtra(Intent.ACTION_PROCESS_TEXT.equals(action)?
                                                       Intent.EXTRA_PROCESS_TEXT:Intent.EXTRA_TEXT);
        if(value==null)return;
        if(value.length()>1200){notice("请选择 1200 字以内的文字。");return;}
        String incoming=value.toString();
        // Never send on receipt of an Intent. Confirm that this is the owner's text.
        if(!editor.getText().toString().isEmpty()||audioReady||recorder!=null){
            notice("先处理手上的文字或语音，再分享新的内容。");return;
        }
        editor.setText(incoming);
        foot.setText("已带入文字，尚未发送。只交给数字人你自己的话。");
        setIntent(new Intent(Intent.ACTION_MAIN));
    }

    private interface Work<T>{T run() throws Exception;}
    private interface Done<T>{void accept(T data);}
    private <T> void job(Work<T> task,Done<T> callback){
        if(busy)return;
        busy=true;updateButtons();
        worker.execute(()->{
            try {
                T result=task.run();
                ui.post(()->{
                    if(isFinishing()||isDestroyed())return;
                    busy=false;updateButtons();callback.accept(result);updateButtons();
                });
            }catch(Exception exc){
                String msg=message(exc);
                ui.post(()->{
                    if(isFinishing()||isDestroyed())return;
                    busy=false;updateButtons();status.setText(msg);
                    if(pendingId!=null)foot.setText("请先刷新核对。未确认的输入仍在，重试会沿用消息编号。");
                });
            }
        });
    }
    private String message(Exception e){
        if(e instanceof javax.net.ssl.SSLException)return "证书校验失败，请检查时间并重新配对。";
        if(e instanceof java.net.SocketTimeoutException)return "连接超时，请先刷新核对是否收到。";
        if(e instanceof java.net.SocketException||e instanceof java.net.UnknownHostException)
            return "电脑没有响应。请检查同一局域网、端口和数字人是否在运行。";
        if(e instanceof IOException&&e.getMessage()!=null&&!e.getMessage().contains("://"))return e.getMessage();
        return "操作未完成，请检查配对或权限。"+e.getClass().getSimpleName();
    }
    private void updateButtons(){
        boolean paired=link!=null, idle=!busy&&recorder==null;
        connect.setText(paired?"重新扫码":"扫码配对");
        connect.setEnabled(idle&&!audioReady);
        disconnect.setEnabled(idle&&paired);
        send.setEnabled(paired&&idle);
        editor.setEnabled(!audioReady&&recorder==null);
        record.setEnabled(paired&&!busy);
        record.setText(recorder!=null?"停止录音":audioReady?"舍弃语音":"录一段语音");
        send.setText(audioReady?"发送语音":"交给数字人");
    }
    private void notice(String msg){Toast.makeText(this,msg,Toast.LENGTH_SHORT).show();}
    private void scan(){
        if(checkSelfPermission(Manifest.permission.CAMERA)!=PackageManager.PERMISSION_GRANTED)
            requestPermissions(new String[]{Manifest.permission.CAMERA},CAMERA);
        else startActivityForResult(new Intent(this,ScanActivity.class),QR);
    }
    @Override public void onRequestPermissionsResult(int code,String[] permissions,int[] res){
        super.onRequestPermissionsResult(code,permissions,res);
        if(res.length==0||res[0]!=PackageManager.PERMISSION_GRANTED){
            notice("没有获得权限，可在系统设置中开启。");return;
        }
        if(code==CAMERA)scan();
        if(code==MIC)recordButton();
    }
    @Override protected void onActivityResult(int code,int result,Intent data){
        super.onActivityResult(code,result,data);
        if(code!=QR||result!=RESULT_OK||data==null||!data.hasExtra("pair"))return;
        String text=data.getStringExtra("pair");
        status.setText("正在核对电脑证书…");
        job(()->Link.pair(getApplicationContext(),text),joined->{
            link=joined;
            feed=null;previous="";cards.removeAllViews();
            refresh(true);
        });
    }
    private void forget(){
        new AlertDialog.Builder(this).setTitle("清除本机连接？")
          .setMessage("本机保存的配对凭证将清除。请同时在电脑端点「解除配对」关闭通道。")
          .setNegativeButton("取消",null).setPositiveButton("清除",(d,w)->{
              if(busy)return;
              getSharedPreferences("phone",MODE_PRIVATE).edit().clear().apply();
              cleanupAudio();link=null;feed=null;previous="";pendingId=null;
              editor.setText("");cards.removeAllViews();headline.setText("");
              status.setText("已清除本机连接");updateButtons();
          }).show();
    }

private void recordButton(){
        if(recorder!=null){endRecording(true);return;}
        if(audioReady){cleanupAudio();foot.setText("语音已舍弃。");updateButtons();return;}
        if(link==null||busy)return;
        if(!editor.getText().toString().trim().isEmpty()){notice("先发送或清空这段文字。");return;}
        if(checkSelfPermission(Manifest.permission.RECORD_AUDIO)!=PackageManager.PERMISSION_GRANTED){
            requestPermissions(new String[]{Manifest.permission.RECORD_AUDIO},MIC);return;
        }
        try{
            recording=File.createTempFile("take",".m4a",getCacheDir());
            recorder=new MediaRecorder();
            recorder.setAudioSource(MediaRecorder.AudioSource.MIC);
            recorder.setOutputFormat(MediaRecorder.OutputFormat.MPEG_4);
            recorder.setAudioEncoder(MediaRecorder.AudioEncoder.AAC);
            recorder.setAudioSamplingRate(44100);
            recorder.setAudioEncodingBitRate(96000);
            recorder.setAudioChannels(1);
            recorder.setOutputFile(recording.getPath());
            recorder.prepare();recorder.start();
            started=SystemClock.elapsedRealtime();
            ui.postDelayed(limit,35000);
            foot.setText("正在录音，切到后台会自动停止。");
        }catch(IOException|RuntimeException exc){
            endRecording(false);
            foot.setText("录音未开始，请检查麦克风权限、占用及存储。");
        }
        updateButtons();
    }
    private void cleanupAudio(){
        if(recording!=null)recording.delete();
        recording=null;audioReady=false;pendingId=null;
    }
    private void endRecording(boolean keep){
        ui.removeCallbacks(limit);
        if(recorder!=null){
            try{recorder.stop();}catch(RuntimeException exc){keep=false;}
            recorder.release();recorder=null;
        }
        if(keep&&recording!=null&&recording.length()>0&&SystemClock.elapsedRealtime()-started>350){
            audioReady=true;
            pendingId=UUID.randomUUID().toString();
            foot.setText("语音已录好。确认后交给数字人识别。");
        }else{
            cleanupAudio();foot.setText("录音太短或已取消。");
        }
        updateButtons();
    }
    private void inbox(){
        if(busy||link==null||recorder!=null)return;
        String txt=editor.getText().toString().trim();
        File take=audioReady?recording:null;
        if(take==null&&txt.isEmpty()){notice("请填入文字或录一段语音。");return;}
        if(take==null&&(pendingId==null||!txt.equals(unconfirmedText))){
            pendingId=UUID.randomUUID().toString();unconfirmedText=txt;
        }
        String id=pendingId;
        Link conn=link;
        foot.setText(take==null?"正在交给数字人…":"正在识别语音…");
        job(()->conn.request("inbox",take!=null?Files.readAllBytes(take.toPath()):txt.getBytes(StandardCharsets.UTF_8),
                    take!=null?"audio/mp4":"text/plain; charset=utf-8",id),result->{
            if(result.optBoolean("accepted"))foot.setText(take==null?"数字人收到了。":"听到  "+result.optString("transcript"));
            else foot.setText(result.optString("detail","这条消息已经处理过了。"));
            if(editor.getText().toString().trim().equals(txt))editor.setText("");
            cleanupAudio();unconfirmedText=null;
            section="wechat";refresh(true);
        });
    }
    private void refresh(boolean force){
        if(link==null||busy||recorder!=null)return;
        Link conn=link;
        if(force)status.setText("正在同步…");
        if(refreshing)return;
        refreshing=true;
        worker.execute(()->{
            try{
                JSONObject latest=conn.get();
                ui.post(()->{
                    refreshing=false;
                    if(link==conn&&!isFinishing()&&!isDestroyed())display(latest,force);
                });
            }catch(Exception error){
                ui.post(()->{
                    refreshing=false;
                    if(link!=conn||isFinishing()||isDestroyed())return;
                    status.setText(message(error));
                    cards.removeAllViews();feed=null;previous="";
                });
            }
        });
    }
    private void display(JSONObject data,boolean force){
            feed=data;
            status.setText("已连接   ·   "+data.optString("emotional","平静")+
                ("thinking".equals(data.optString("activity"))?"   ·   正在想":""));
            if(!data.optString("error").isEmpty())status.setText(data.optString("error"));
            render(force);
    }
    private void switchTo(String tab){
        section=tab;
        render(true);
    }
    private static String date(JSONObject item){
        return new SimpleDateFormat("MM 月 dd 日    HH:mm",Locale.CHINA)
            .format(new Date((long)(item.optDouble("at")*1000)));
    }
    private void render(boolean force){
        boolean chat="wechat".equals(section);
        paint(chatTab,chat);paint(momentsTab,!chat);
        if(feed==null)return;
        JSONArray rows=feed.optJSONArray("items");
        if(rows==null)return;
        String key=section+rows.toString();
        if(!force&&previous.equals(key))return;
        previous=key;
        cards.removeAllViews();
        headline.setText(chat?"和你的对话  ·  最新在前":"她写下的动态  ·  最新在前");
        for(int i=0;i<rows.length();i++){
            JSONObject item=rows.optJSONObject(i);
            if(item==null||!section.equals(item.optString("app")))continue;
            String status=item.optString("status"),body=item.optString("body"),id=item.optString("id");
            if(!id.matches("[0-9a-f]{32}"))continue;
            LinearLayout card=stack(LinearLayout.VERTICAL);
            card.setPadding(dp(16),dp(12),dp(16),dp(15));card.setBackground(bg(PAPER,20));
            add(card,words(date(item)+"    "+item.optString("label"),12,DIM),0);
            if(!chat)add(card,words(item.optString("title"),17,GOLD),2);
            TextView content=words(body,17,TEXT);
            content.setTextIsSelectable(true);add(card,content,3);
            if("draft".equals(status)||"opened".equals(status)){
                Button forward=button(chat?"在微信选择朋友":"分享动态卡",true,v->share(item,false));
                Button copy=button("复制并打开微信",false,v->share(item,true));
                add(card,strip(forward,copy),9);
                if("opened".equals(status)){
                    add(card,words("请在微信中核对。若没有发出，可以重新打开或搁置。",13,DIM),6);
                    add(card,button(chat?"已核对，确实发给本人":"已核对，确实发到朋友圈",false,v->{
                        if(busy){notice("请稍候再确认");return;}
                        new AlertDialog.Builder(this).setTitle("记录已发送？")
                            .setMessage("只有在数字人的微信中确认看到这条内容后才标记。这一步不会发送。")
                            .setNegativeButton("返回",null).setPositiveButton("已核对",(d,w)->mark(id,"confirmed")).show();
                    }),6);
                }
                add(card,button("搁置",false,v->mark(id,"shelved")),6);
            }
            add(cards,card,10);
        }
        if(cards.getChildCount()==0)add(cards,words(chat?"还没有微信来信。":"她还没有想发的动态。",15,DIM),16);
    }
    private void mark(String id,String state){
        Link conn=link;
        if(conn==null||busy){notice("同步中，请稍后再试。");return;}
        job(()->conn.post("action/"+id,state),result->refresh(true));
    }
    private void share(JSONObject item,boolean copy){
        if(busy||link==null||recorder!=null){notice("请等同步或录音结束。");return;}
        String body=item.optString("body"),id=item.optString("id");
        boolean moment="moments".equals(item.optString("app"));
        String ask=moment?(copy?"复制文字后，请在微信朋友圈编辑并确认发布。":"将这条动态交给微信。请选择朋友圈，核对可见范围后再发表。"):
                              "请在微信选择你自己的聊天窗口，核对收件人后再发送。";
        new AlertDialog.Builder(this).setTitle("核对数字人的专用微信号")
          .setMessage(ask+"\n\n"+body)
          .setNegativeButton("取消",null)
          .setPositiveButton("继续",(d,v)->{
            if(busy||link==null||!active){notice("请稍后再试。");return;}
            Link conn=link;
            // Check current status after the confirmation, before opening WeChat.
            job(()->{
                JSONArray latest=conn.get().getJSONArray("items");
                boolean ok=false;
                for(int i=0;i<latest.length();i++){
                    JSONObject r=latest.getJSONObject(i);
                    if(id.equals(r.optString("id"))&&body.equals(r.optString("body"))&&
                       ("draft".equals(r.optString("status"))||"opened".equals(r.optString("status"))))
                        ok=true;
                }
                if(!ok)throw new IOException("这条内容已撤回或处理。请刷新。");
                return moment&&!copy&&BuildInfo.APP_ID.isEmpty()?CardProvider.create(this,body,date(item)):Uri.EMPTY;
            },uri->{
                if(!active||link!=conn)return;
                try {
                    if(copy){
                        Intent home=getPackageManager().getLaunchIntentForPackage("com.tencent.mm");
                        if(home==null)throw new ActivityNotFoundException();
                        ClipboardManager clipboard=(ClipboardManager)getSystemService(CLIPBOARD_SERVICE);
                        ClipData clip=ClipData.newPlainText("数字人",body);
                        PersistableBundle extras=new PersistableBundle();
                        extras.putBoolean("android.content.extra.IS_SENSITIVE",true);
                        clip.getDescription().setExtras(extras);
                        clipboard.setPrimaryClip(clip);
                        startActivity(home);
                    }else if(!BuildInfo.APP_ID.isEmpty()){
                        if(!WxShare.send(this,moment,body,id)){notice("微信未接受分享。可复制文字后在微信确认。");return;}
                    }else{
                        Intent out=new Intent(Intent.ACTION_SEND).setPackage("com.tencent.mm");
                        if(moment){
                            out.setType("image/png").putExtra(Intent.EXTRA_STREAM,uri);
                            out.setClipData(ClipData.newUri(getContentResolver(),"数字人",uri));
                            out.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
                        }else out.setType("text/plain").putExtra(Intent.EXTRA_TEXT,body);
                        startActivity(out);
                    }
                    mark(id,"opened");
                }catch(ActivityNotFoundException|SecurityException e){
                    notice("没有找到可用的微信入口，请检查微信是否安装或尝试复制文字。");
                }
            });
          }).show();
    }
    @Override protected void onResume(){
        super.onResume();
        active=true;
        ui.removeCallbacks(tick);ui.postDelayed(tick,800);
    }
    @Override protected void onPause(){
        active=false;ui.removeCallbacks(tick);
        if(recorder!=null)endRecording(true);
        super.onPause();
    }
    @Override protected void onDestroy(){
        ui.removeCallbacksAndMessages(null);
        worker.shutdown();
        cleanupAudio();
        super.onDestroy();
    }
}
