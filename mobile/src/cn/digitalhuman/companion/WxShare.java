package cn.digitalhuman.companion;
import android.content.Context;
import com.tencent.mm.opensdk.modelmsg.*;
import com.tencent.mm.opensdk.openapi.*;

/** Only packaged in the OpenSDK variant, with the user's own registered app ID. */
final class WxShare {
    static boolean send(Context context,boolean moments,String text,String id){
        IWXAPI client=WXAPIFactory.createWXAPI(context.getApplicationContext(),BuildInfo.APP_ID,true);
        try{
            if(!client.isWXAppInstalled()||!client.registerApp(BuildInfo.APP_ID))return false;
            WXMediaMessage content=new WXMediaMessage(new WXTextObject(text));
            content.description=text;
            SendMessageToWX.Req share=new SendMessageToWX.Req();
            share.transaction="draft-"+id;
            share.message=content;
            share.scene=moments?SendMessageToWX.Req.WXSceneTimeline:SendMessageToWX.Req.WXSceneSession;
            return share.checkArgs()&&client.sendReq(share);
        }catch(RuntimeException e){return false;}
        finally{client.detach();}
    }
}
