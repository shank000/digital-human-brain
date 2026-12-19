package cn.digitalhuman.companion.wxapi;
import android.app.Activity;
import android.content.Intent;
import android.os.Bundle;
import android.widget.Toast;
import com.tencent.mm.opensdk.modelbase.*;
import com.tencent.mm.opensdk.openapi.*;
import cn.digitalhuman.companion.BuildInfo;

/** OpenSDK callbacks never count as evidence of a post or of the recipient. */
public final class WXEntryActivity extends Activity implements IWXAPIEventHandler {
    @Override public void onCreate(Bundle data){super.onCreate(data);handle(getIntent());}
    @Override public void onNewIntent(Intent intent){super.onNewIntent(intent);setIntent(intent);handle(intent);}
    private void handle(Intent intent){
        IWXAPI api=WXAPIFactory.createWXAPI(getApplicationContext(),BuildInfo.APP_ID,true);
        try{if(!api.handleIntent(intent,this))finish();}
        catch(RuntimeException e){finish();}
        finally{api.detach();}
    }
    public void onReq(BaseReq req){finish();}
    public void onResp(BaseResp response){
        Toast.makeText(this,"请在微信里核对实际结果。",Toast.LENGTH_SHORT).show();
        finish();
    }
}
