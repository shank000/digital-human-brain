package cn.digitalhuman.companion;

import android.app.Activity;
import android.content.Intent;
import android.graphics.Color;
import android.graphics.SurfaceTexture;
import android.hardware.Camera;
import android.os.Bundle;
import android.view.*;
import android.widget.*;
import com.google.zxing.*;
import com.google.zxing.common.HybridBinarizer;
import com.google.zxing.qrcode.QRCodeReader;
import java.io.IOException;
import java.util.concurrent.Executors;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.atomic.AtomicBoolean;

/** Only inspect camera frames while this screen is open. No screenshots or files. */
@SuppressWarnings("deprecation")
public final class ScanActivity extends Activity implements TextureView.SurfaceTextureListener {
    private TextureView preview;
    private Camera camera;
    private final ExecutorService worker=Executors.newSingleThreadExecutor();
    private final AtomicBoolean processing=new AtomicBoolean(false);
    private boolean running;
    private long lastFrame;

    @Override public void onCreate(Bundle state){
        super.onCreate(state);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        FrameLayout stage=new FrameLayout(this);
        stage.setBackgroundColor(Color.BLACK);
        preview=new TextureView(this);
        stage.addView(preview,new FrameLayout.LayoutParams(-1,-1));
        preview.setSurfaceTextureListener(this);
        TextView hint=new TextView(this);
        hint.setText("对准电脑上数字人的配对码\n请把整个方码放在画面中央");
        hint.setTextColor(Color.WHITE);
        hint.setTextSize(17);
        hint.setGravity(Gravity.CENTER);
        hint.setPadding(32,48,32,90);
        hint.setBackgroundColor(0xc010181b);
        stage.addView(hint,new FrameLayout.LayoutParams(-1,-2,Gravity.BOTTOM));
        Button cancel=new Button(this);
        cancel.setText("返回");
        cancel.setOnClickListener(v->finish());
        FrameLayout.LayoutParams top=new FrameLayout.LayoutParams(-2,-2,Gravity.TOP|Gravity.START);
        top.setMargins(22,98,22,22);
        stage.addView(cancel,top);
        setContentView(stage);
    }
    private void open(){
        if(!running||camera!=null||!preview.isAvailable()||isFinishing())return;
        try {
            Camera.CameraInfo info=new Camera.CameraInfo();
            int id=0;
            for(;id<Camera.getNumberOfCameras();id++){
                Camera.getCameraInfo(id,info);
                if(info.facing==Camera.CameraInfo.CAMERA_FACING_BACK)break;
            }
            if(id==Camera.getNumberOfCameras())throw new IOException("需要后置相机");
            Camera active=Camera.open(id);
            camera=active;
            Camera.Parameters p=active.getParameters();
            Camera.Size best=null;
            for(Camera.Size size:p.getSupportedPreviewSizes()){
                if(best==null||Math.abs(1280-size.width)<Math.abs(1280-best.width))best=size;
            }
            p.setPreviewSize(best.width,best.height);
            p.setPreviewFormat(android.graphics.ImageFormat.NV21);
            if(p.getSupportedFocusModes().contains(Camera.Parameters.FOCUS_MODE_CONTINUOUS_PICTURE))
                p.setFocusMode(Camera.Parameters.FOCUS_MODE_CONTINUOUS_PICTURE);
            else if(p.getSupportedFocusModes().contains(Camera.Parameters.FOCUS_MODE_CONTINUOUS_VIDEO))
                p.setFocusMode(Camera.Parameters.FOCUS_MODE_CONTINUOUS_VIDEO);
            active.setParameters(p);
            int rotation=getWindowManager().getDefaultDisplay().getRotation()*90;
            int degrees=(info.orientation-rotation+360)%360;
            active.setDisplayOrientation(degrees);
            int width=best.width,height=best.height;
            int w=degrees%180==0?width:height, h=degrees%180==0?height:width;
            float scale=Math.min((float)((View)preview.getParent()).getWidth()/w,
                                 (float)((View)preview.getParent()).getHeight()/h);
            preview.setLayoutParams(new FrameLayout.LayoutParams((int)(w*scale),(int)(h*scale),Gravity.CENTER));
            active.setPreviewTexture(preview.getSurfaceTexture());
            active.setPreviewCallbackWithBuffer((data,owner)->{
                if(data==null||owner!=camera)return;
                long now=android.os.SystemClock.elapsedRealtime();
                if(now-lastFrame<105||!processing.compareAndSet(false,true)){
                    owner.addCallbackBuffer(data);return;
                }
                lastFrame=now;
                worker.execute(()->{
                    String ticket=read(data,width,height);
                    runOnUiThread(()->{
                        processing.set(false);
                        if(camera!=owner||!running||isFinishing())return;
                        if(ticket!=null){
                            setResult(RESULT_OK,new Intent().putExtra("pair",ticket));
                            finish();
                        }else owner.addCallbackBuffer(data);
                    });
                });
            });
            active.addCallbackBuffer(new byte[width*height*3/2]);
            active.startPreview();
        }catch(Exception e){
            closeCamera();
            Toast.makeText(this,"无法开启扫码。请检查相机权限和占用情况。",Toast.LENGTH_LONG).show();
            finish();
        }
    }
    private String read(byte[] data,int width,int height){
        int side=Math.min(width,height);
        PlanarYUVLuminanceSource plane=new PlanarYUVLuminanceSource(
                data,width,height,(width-side)/2,(height-side)/2,side,side,false);
        try {
            String payload=new QRCodeReader().decode(new BinaryBitmap(new HybridBinarizer(plane))).getText();
            if("cn.digitalhuman.room".equals(getPackageName()))
                return payload.length()<140 && payload.startsWith("https://") && payload.contains("/pair#") ? payload : null;
            return payload.length()<1024&&payload.contains("\"ticket\"")&&payload.contains("\"pin\"")?payload:null;
        }catch(ReaderException|IllegalArgumentException ignore){
            return null;
        }
    }
    private void closeCamera(){
        if(camera!=null){
            Camera current=camera;camera=null;
            try {current.setPreviewCallbackWithBuffer(null);current.stopPreview();}
            finally {current.release();}
        }
    }
    @Override public void onResume(){super.onResume();running=true;open();}
    @Override public void onPause(){running=false;closeCamera();super.onPause();}
    @Override public void onDestroy(){worker.shutdownNow();super.onDestroy();}
    public void onSurfaceTextureAvailable(SurfaceTexture s,int w,int h){open();}
    public void onSurfaceTextureSizeChanged(SurfaceTexture s,int w,int h){}
    public void onSurfaceTextureUpdated(SurfaceTexture s){}
    public boolean onSurfaceTextureDestroyed(SurfaceTexture s){closeCamera();return true;}
}
