package cn.digitalhuman.framecheck;

import android.app.Instrumentation;
import android.app.UiAutomation;
import android.os.Build;
import android.os.Bundle;
import android.os.SystemClock;
import android.util.Base64;
import android.util.Xml;
import android.view.accessibility.AccessibilityNodeInfo;
import java.io.IOException;
import java.io.StringWriter;
import java.nio.charset.StandardCharsets;
import org.xmlpull.v1.XmlSerializer;

/** One read of a changing video page on the project emulator. No background service or input. */
public class FrameCheck extends Instrumentation {
    protected String app="com.ss.android.ugc.aweme.mobile";
    private int remaining=700;

    @Override public void onCreate(Bundle args) {
        super.onCreate(args);
        start();
    }

    private void read(AccessibilityNodeInfo node,XmlSerializer xml,int depth) throws IOException {
        if (node==null) throw new IllegalStateException();
        if (--remaining<0 || depth>55) throw new IOException();
        if (!node.isVisibleToUser()) return;
        if (!app.contentEquals(String.valueOf(node.getPackageName())) || node.isPassword()
                || (node.isEditable() && (node.isFocused() || (!node.isShowingHintText()
                    && node.getText()!=null && node.getText().length()>0)))) throw new SecurityException();
        xml.startTag(null,"node").attribute(null,"package",app);
        if (this instanceof Preview) {
            android.graphics.Rect r=new android.graphics.Rect();
            node.getBoundsInScreen(r);
            xml.attribute(null,"bounds","["+r.left+","+r.top+"]["+r.right+","+r.bottom+"]")
                .attribute(null,"class",String.valueOf(node.getClassName()))
                .attribute(null,"selected",String.valueOf(node.isSelected()))
                .attribute(null,"enabled",String.valueOf(node.isEnabled()))
                .attribute(null,"clickable",String.valueOf(node.isClickable()));
            if (node.getViewIdResourceName()!=null) xml.attribute(null,"resource-id",node.getViewIdResourceName());
        }
        if (!node.isEditable()) {
            CharSequence text=node.getText(),desc=node.getContentDescription();
            if (text!=null) xml.attribute(null,"text",text.toString());
            if (desc!=null) xml.attribute(null,"content-desc",desc.toString());
        }
        for (int i=0;i<node.getChildCount();i++) read(node.getChild(i),xml,depth+1);
        xml.endTag(null,"node");
    }

    protected String snapshot(UiAutomation probe) throws IOException {
        remaining=700;
        AccessibilityNodeInfo root=probe.getRootInActiveWindow();
        if (root==null) return "changing";
        StringWriter buffer=new StringWriter();
        XmlSerializer xml=Xml.newSerializer();
        xml.setOutput(buffer);
        xml.startTag(null,"hierarchy");
        read(root,xml,0);
        xml.endTag(null,"hierarchy");
        xml.flush();
        AccessibilityNodeInfo end=probe.getRootInActiveWindow();
        if (end==null || root.getWindowId()!=end.getWindowId()
                || !app.contentEquals(String.valueOf(end.getPackageName()))) return "changing";
        byte[] data=buffer.toString().getBytes(StandardCharsets.UTF_8);
        if (data.length>131072) return "unreadable";
        return Base64.encodeToString(data,Base64.NO_WRAP);
    }

    private String check() throws IOException {
        if (!"ranchu".equals(Build.HARDWARE)) return "private";
        UiAutomation probe=getUiAutomation(UiAutomation.FLAG_DONT_SUPPRESS_ACCESSIBILITY_SERVICES);
        // The first accessibility window or a child can be replaced mid-frame.
        for (int attempt=0;attempt<4;attempt++) {
            if (attempt>0) SystemClock.sleep(120);
            try {
                String result=snapshot(probe);
                if (!"changing".equals(result)) return result;
            } catch (IllegalStateException changed) {
                // Discard the entire partial tree.
            }
        }
        return "changing";
    }

    @Override public void onStart() {
        Bundle result=new Bundle();
        try {
            result.putString("digitalhuman_view",check());
        } catch (SecurityException e) {
            result.putString("digitalhuman_view","private");
        } catch (IOException | RuntimeException e) {
            result.putString("digitalhuman_view","unreadable");
            result.putString("digitalhuman_reason",remaining<0?"TooManyNodes":e.getClass().getSimpleName());
        }
        finish(-1,result);
    }
}
