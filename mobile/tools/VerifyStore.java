import com.android.apksig.ApkVerifier;
import java.io.File;
import java.security.GeneralSecurityException;
import java.security.MessageDigest;
import java.util.HexFormat;

/** Verify a downloaded APK with the Android SDK library before installation. */
public final class VerifyStore {
    public static void main(String[] args) throws Exception {
        ApkVerifier.Result result = new ApkVerifier.Builder(new File(args[0]))
            .setMinCheckedPlatformVersion(34).setMaxCheckedPlatformVersion(34).build().verify();
        if (!result.isVerified() || result.getSignerCertificates().size()!=1 ||
                !(result.isVerifiedUsingV2Scheme() || result.isVerifiedUsingV3Scheme()
                  || result.isVerifiedUsingV31Scheme())) {
            throw new GeneralSecurityException("APK signature check failed");
        }
        System.out.println(HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256")
                .digest(result.getSignerCertificates().get(0).getEncoded())));
    }
}
