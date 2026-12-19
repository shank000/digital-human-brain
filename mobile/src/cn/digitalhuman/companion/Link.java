package cn.digitalhuman.companion;

import android.content.Context;
import android.content.SharedPreferences;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import android.util.Base64;
import org.json.JSONObject;

import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.security.*;
import java.security.cert.*;
import javax.crypto.*;
import javax.crypto.spec.GCMParameterSpec;
import javax.net.ssl.*;

/** The QR conveys a single-use ticket and the SHA-256 of a private LAN certificate. */
final class Link {
    private final SharedPreferences prefs;
    private final String address,pin,token;
    private static final String ALIAS="digitalhuman.phone.key";
    private static final int MODE=Base64.NO_WRAP;

    private Link(Context c,String origin,String fingerprint,String secret) throws Exception {
        prefs=c.getSharedPreferences("phone",Context.MODE_PRIVATE);
        URL url=new URL(origin);
        if (!"https".equals(url.getProtocol()) || !url.getHost().matches("[0-9.]{7,15}") ||
            !InetAddress.getByName(url.getHost()).isSiteLocalAddress() ||
            url.getPort()<=0 || url.getPort()>65535 || !url.getFile().isEmpty() ||
            url.getUserInfo()!=null || url.getRef()!=null || !fingerprint.matches("[0-9a-f]{64}"))
            throw new IOException("请扫描本机数字人页面内的局域网配对码。");
        address=origin;
        pin=fingerprint;
        token=secret;
    }

    private static SecretKey key() throws Exception {
        KeyStore keys=KeyStore.getInstance("AndroidKeyStore");
        keys.load(null);
        if (keys.containsAlias(ALIAS))return (SecretKey)keys.getKey(ALIAS,null);
        KeyGenerator gen=KeyGenerator.getInstance("AES","AndroidKeyStore");
        gen.init(new KeyGenParameterSpec.Builder(ALIAS,KeyProperties.PURPOSE_ENCRYPT|KeyProperties.PURPOSE_DECRYPT)
            .setBlockModes(KeyProperties.BLOCK_MODE_GCM).setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE).build());
        return gen.generateKey();
    }

    static Link saved(Context c) throws Exception {
        SharedPreferences p=c.getSharedPreferences("phone",Context.MODE_PRIVATE);
        if(!p.contains("box"))return null;
        Cipher cipher=Cipher.getInstance("AES/GCM/NoPadding");
        cipher.init(Cipher.DECRYPT_MODE,key(),new GCMParameterSpec(128,Base64.decode(p.getString("iv",""),MODE)));
        byte[] raw=cipher.doFinal(Base64.decode(p.getString("box",""),MODE));
        JSONObject row=new JSONObject(new String(raw,StandardCharsets.UTF_8));
        return new Link(c,row.getString("url"),row.getString("pin"),row.getString("token"));
    }

    static Link pair(Context c,String raw) throws Exception {
        JSONObject qr=new JSONObject(raw);
        String ticket=qr.getString("ticket");
        if(qr.getInt("v")!=1||!ticket.matches("[A-Za-z0-9_-]{40,55}"))throw new IOException("不是数字人配对码。");
        Link guest=new Link(c,qr.getString("url"),qr.getString("pin"),"");
        JSONObject r=guest.post("pair",ticket);
        String token=r.getString("token");
        if(!token.matches("[A-Za-z0-9_-]{40,55}"))throw new IOException("配对响应无效。");
        Link activated=new Link(c,guest.address,guest.pin,token);
        Cipher box=Cipher.getInstance("AES/GCM/NoPadding");
        box.init(Cipher.ENCRYPT_MODE,key());
        qr.remove("ticket");
        qr.put("token",token);
        byte[] data=box.doFinal(qr.toString().getBytes(StandardCharsets.UTF_8));
        if(!activated.prefs.edit().putString("box",Base64.encodeToString(data,MODE))
               .putString("iv",Base64.encodeToString(box.getIV(),MODE)).commit())
            throw new IOException("手机存储空间不足。请从电脑解除配对。");
        return activated;
    }

    private SSLSocketFactory ssl() throws Exception {
        SSLContext context=SSLContext.getInstance("TLS");
        X509TrustManager check=new X509TrustManager(){
            public X509Certificate[] getAcceptedIssuers(){return new X509Certificate[0];}
            public void checkClientTrusted(X509Certificate[] c,String a)throws CertificateException{throw new CertificateException();}
            public void checkServerTrusted(X509Certificate[] c,String a)throws CertificateException{
                if(c==null||c.length<1)throw new CertificateException("无证书");
                c[0].checkValidity();
                try{
                    byte[] fingerprint=MessageDigest.getInstance("SHA-256").digest(c[0].getEncoded());
                    byte[] expected=new byte[32];
                    for(int i=0;i<32;i++)expected[i]=(byte)Integer.parseInt(pin.substring(2*i,2*i+2),16);
                    if(!MessageDigest.isEqual(fingerprint,expected))throw new CertificateException("电脑证书已经变更，请重新配对。");
                }catch(NoSuchAlgorithmException e){throw new CertificateException(e);}
            }
        };
        context.init(null,new TrustManager[]{check},new SecureRandom());
        return context.getSocketFactory();
    }

    JSONObject get() throws Exception{return request("feed",null,"",null);}
    JSONObject post(String what,String text) throws Exception{
        return request(what,text.getBytes(StandardCharsets.UTF_8),"text/plain; charset=utf-8",null);
    }
    JSONObject request(String path,byte[] bytes,String type,String id) throws Exception{
        HttpsURLConnection c=(HttpsURLConnection)new URL(address+"/v1/"+path).openConnection(Proxy.NO_PROXY);
        try{
            c.setSSLSocketFactory(ssl());
            c.setInstanceFollowRedirects(false);
            c.setUseCaches(false);
            c.setConnectTimeout(6500);
            c.setReadTimeout(65000);
            c.setRequestProperty("X-DigitalHuman-Phone","1");
            if(!token.isEmpty())c.setRequestProperty("Authorization","Bearer "+token);
            if(id!=null)c.setRequestProperty("X-DigitalHuman-Message",id);
            if(bytes!=null){
                c.setRequestMethod("POST");c.setDoOutput(true);
                c.setRequestProperty("Content-Type",type);
                c.setFixedLengthStreamingMode(bytes.length);
                try(OutputStream out=c.getOutputStream()){out.write(bytes);}
            }
            int code=c.getResponseCode();
            if(code==401)throw new IOException("连接已失效，请在电脑端重新配对。");
            if(code>=300&&code<400)throw new IOException("拒绝重定向，请检查电脑地址。");
            try(InputStream in=code>=400?c.getErrorStream():c.getInputStream()){
                if(in==null)throw new IOException("连接异常 "+code);
                ByteArrayOutputStream buffer=new ByteArrayOutputStream();
                byte[] block=new byte[4096];
                int size;
                while((size=in.read(block))!=-1){
                    if(buffer.size()+size>262144)throw new IOException("响应过长。");
                    buffer.write(block,0,size);
                }
                JSONObject result=new JSONObject(buffer.toString("UTF-8"));
                if(code>=400)throw new IOException(result.optString("detail","手机通道暂不可用。"));
                return result;
            }
        }finally{c.disconnect();}
    }
}
