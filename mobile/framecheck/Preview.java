package cn.digitalhuman.framecheck;

import android.accessibilityservice.AccessibilityServiceInfo;
import android.app.UiAutomation;
import android.os.Build;
import android.os.Bundle;
import android.os.SystemClock;

/** A bounded set of fresh UI trees. The host must validate each tree before taking a screenshot. */
public final class Preview extends FrameCheck {
    private boolean single;
    @Override public void onCreate(Bundle args) {
        app=args==null?null:args.getString("page");
        single=args!=null && "yes".equals(args.getString("single"));
        super.onCreate(args);
    }

    private boolean permitted() {
        return ("tv.danmaku.bili".equals(app)
            || "com.zhihu.android".equals(app) || "com.zhihu.android.lite".equals(app)
            || "com.ss.android.ugc.aweme.mobile".equals(app) || "cn.digitalhuman.reader".equals(app)
            || "com.google.android.deskclock".equals(app) || "com.google.android.calculator".equals(app)
            || "com.google.android.youtube".equals(app) || "com.google.android.apps.youtube.music".equals(app)
            || "org.fdroid.fdroid".equals(app)
            || "com.google.android.apps.nexuslauncher".equals(app) || "com.android.launcher3".equals(app)
            || "com.google.android.apps.launcher".equals(app));
    }

    @Override public void onStart() {
        Bundle result=new Bundle();
        try {
            if (!"ranchu".equals(Build.HARDWARE)) throw new SecurityException();
            if (!permitted()) {
                result.putString("digitalhuman_view","unsupported");
                sendStatus(1,result);
                return;
            }
            UiAutomation probe=getUiAutomation(UiAutomation.FLAG_DONT_SUPPRESS_ACCESSIBILITY_SERVICES);
            AccessibilityServiceInfo info=probe.getServiceInfo();
            info.flags|=AccessibilityServiceInfo.FLAG_REPORT_VIEW_IDS;
            info.flags&=~AccessibilityServiceInfo.FLAG_INCLUDE_NOT_IMPORTANT_VIEWS;
            probe.setServiceInfo(info);
            // No service, pixel access, input injection, network or file writes.
            long start=SystemClock.elapsedRealtime();
            for (int n=0;n<5 && SystemClock.elapsedRealtime()-start<1800;n++) {
                if (n>0) SystemClock.sleep(310);
                String check="changing";
                for (int retry=0;retry<3 && "changing".equals(check);retry++) {
                    if (retry>0) SystemClock.sleep(95);
                    try { check=snapshot(probe); }
                    catch (IllegalStateException switched) { check="changing"; }
                }
                result.putString("digitalhuman_view",check);
                sendStatus(1,result);
                if (single || "changing".equals(check) || "unreadable".equals(check)) break;
            }
        } catch (SecurityException denied) {
            result.putString("digitalhuman_view","private");
            sendStatus(1,result);
        } catch (Exception changed) {
            result.putString("digitalhuman_view","unreadable");
            sendStatus(1,result);
        } finally {
            finish(-1,new Bundle());
        }
    }
}
