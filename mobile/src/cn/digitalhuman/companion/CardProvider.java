package cn.digitalhuman.companion;

import android.content.*;
import android.database.*;
import android.graphics.*;
import android.net.Uri;
import android.os.ParcelFileDescriptor;
import android.provider.OpenableColumns;
import android.text.*;
import java.io.*;
import java.util.UUID;

/** Read grants are issued for one short-lived PNG. The database is never exposed. */
public final class CardProvider extends ContentProvider {
    private static final String AUTH="cn.digitalhuman.companion.card";
    private static final long TTL=15*60*1000L;
    private static File dir(Context c){return new File(c.getCacheDir(),"moments");}
    static void clearExpired(Context c){
        File[] items=dir(c).listFiles();
        if(items!=null)for(File file:items)
            if(file.lastModified()<System.currentTimeMillis()-TTL)file.delete();
    }
    static Uri create(Context c,String message,String stamp)throws IOException{
        if(!dir(c).isDirectory()&&!dir(c).mkdirs())throw new IOException("手机上无法保存分享卡片。");
        clearExpired(c);
        File file=new File(dir(c),UUID.randomUUID()+".png");
        Bitmap image=Bitmap.createBitmap(1080,1350,Bitmap.Config.ARGB_8888);
        try(FileOutputStream out=new FileOutputStream(file)){
            Canvas cv=new Canvas(image);
            Paint brush=new Paint(Paint.ANTI_ALIAS_FLAG);
            brush.setShader(new LinearGradient(0,0,960,1340,0xff23474b,0xff101c24,Shader.TileMode.CLAMP));
            cv.drawRect(0,0,1080,1350,brush);
            brush.setShader(null);
            brush.setColor(0x1510c8c0);cv.drawCircle(1040,100,600,brush);
            brush.setColor(0x14ffbf8f);cv.drawCircle(115,1330,410,brush);
            brush.setColor(0xfff9c69a);brush.setTextSize(37);
            cv.drawText("数字人    /    画室手记",91,139,brush);
            brush.setTextSize(31);brush.setColor(0xffbdd9d4);
            cv.drawText(stamp,91,203,brush);
            cv.drawLine(91,263,986,263,brush);
            TextPaint paint=new TextPaint(Paint.ANTI_ALIAS_FLAG);
            paint.setTextSize(57);paint.setColor(0xfffff6eb);
            StaticLayout layout;
            do{
                layout=StaticLayout.Builder.obtain(message,0,message.length(),paint,895)
                    .setLineSpacing(8,1.23f).setIncludePad(false).build();
                if(layout.getHeight()<850)break;
                paint.setTextSize(paint.getTextSize()-2);
            }while(paint.getTextSize()>=24);
            if(layout.getHeight()>=850)throw new IOException("内容较长，请复制文字到微信。");
            cv.save();cv.translate(92,337+Math.max(0,(700-layout.getHeight())*.3f));
            layout.draw(cv);cv.restore();
            brush.setColor(0xffedc9a4);
            for(int i=0;i<12;i++){
                cv.save();cv.rotate(-55+i*10,925,1228);
                cv.drawOval(905,1146,945,1228,brush);cv.restore();
            }
            brush.setColor(0xffbad0ce);brush.setTextSize(29);
            cv.drawText("DIGITALHUMAN     ·     数字人",91,1232,brush);
            if(!image.compress(Bitmap.CompressFormat.PNG,100,out))throw new IOException("分享卡片生成失败。");
        }finally{image.recycle();}
        return new Uri.Builder().scheme("content").authority(AUTH).appendPath(file.getName()).build();
    }
    private File find(Uri uri) {
        if(!AUTH.equals(uri.getAuthority())||uri.getPathSegments().size()!=1)return null;
        String name=uri.getLastPathSegment();
        if(name==null||!name.matches("[0-9a-f-]{36}\\.png"))return null;
        File f=new File(dir(getContext()),name);
        return f.isFile()&&System.currentTimeMillis()-f.lastModified()<TTL?f:null;
    }
    @Override public boolean onCreate(){return true;}
    @Override public String getType(Uri uri){return find(uri)==null?null:"image/png";}
    @Override public Cursor query(Uri uri,String[] cols,String s,String[] a,String order){
        File file=find(uri);
        if(file==null)return null;
        String[] keys=cols==null?new String[]{OpenableColumns.DISPLAY_NAME,OpenableColumns.SIZE}:cols;
        MatrixCursor result=new MatrixCursor(keys);
        MatrixCursor.RowBuilder row=result.newRow();
        for(String key:keys)row.add(OpenableColumns.DISPLAY_NAME.equals(key)?"DigitalHuman.png":
                OpenableColumns.SIZE.equals(key)?Long.valueOf(file.length()):null);
        return result;
    }
    @Override public ParcelFileDescriptor openFile(Uri uri,String mode)throws FileNotFoundException{
        File file=find(uri);
        if(!"r".equals(mode)||file==null)throw new FileNotFoundException("分享卡片已过期");
        return ParcelFileDescriptor.open(file,ParcelFileDescriptor.MODE_READ_ONLY);
    }
    @Override public int delete(Uri u,String s,String[] a){throw new UnsupportedOperationException();}
    @Override public int update(Uri u,ContentValues v,String s,String[] a){throw new UnsupportedOperationException();}
    @Override public Uri insert(Uri u,ContentValues v){throw new UnsupportedOperationException();}
}
