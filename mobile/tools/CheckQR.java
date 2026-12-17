import com.google.zxing.*;
import com.google.zxing.common.HybridBinarizer;
import com.google.zxing.qrcode.QRCodeReader;
import java.awt.image.BufferedImage;
import javax.imageio.ImageIO;

/** Exercise the same luminance path as the phone. Only used with test tickets over pipes. */
public class CheckQR {
    public static void main(String[] args)throws Exception{
        BufferedImage im=ImageIO.read(System.in);
        int width=im.getWidth(),height=im.getHeight();
        byte[] pixels=new byte[width*height];
        for(int y=0;y<height;y++)for(int x=0;x<width;x++)
            pixels[x*height+(height-y-1)]=(byte)(im.getRGB(x,y)&255);
        PlanarYUVLuminanceSource src=new PlanarYUVLuminanceSource(
            pixels,height,width,0,0,height,width,false);
        String data=new QRCodeReader().decode(new BinaryBitmap(new HybridBinarizer(src))).getText();
        System.out.write(data.getBytes(java.nio.charset.StandardCharsets.UTF_8));
    }
}
