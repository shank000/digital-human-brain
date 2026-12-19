import com.android.apksig.ApkSigner;
import com.android.apksig.ApkVerifier;
import java.io.*;
import java.security.*;
import java.security.cert.X509Certificate;
import java.util.*;

public final class Sign {
    public static void main(String[] args)throws Exception{
        KeyStore ks=KeyStore.getInstance("PKCS12");
        char[] secret=System.getenv("DIGITALHUMAN_STORE_PASS").toCharArray();
        try(InputStream f=new FileInputStream(args[0])){ks.load(f,secret);}
        PrivateKey key=(PrivateKey)ks.getKey("digitalhuman",secret);
        X509Certificate cert=(X509Certificate)ks.getCertificate("digitalhuman");
        Arrays.fill(secret,'\0');
        ApkSigner.SignerConfig signer=new ApkSigner.SignerConfig.Builder("DIGITALHUMAN",key,Collections.singletonList(cert)).build();
        File target=new File(args[2]);
        new ApkSigner.Builder(Collections.singletonList(signer)).setInputApk(new File(args[1])).setOutputApk(target)
            .setMinSdkVersion(26).setV1SigningEnabled(false).setV2SigningEnabled(true)
            .setV3SigningEnabled(true).setV4SigningEnabled(false).build().sign();
        ApkVerifier.Result r=new ApkVerifier.Builder(target).setMinCheckedPlatformVersion(26).build().verify();
        if(!r.isVerified()||!r.isVerifiedUsingV2Scheme()||!r.isVerifiedUsingV3Scheme()
                ||!r.getSignerCertificates().contains(cert))throw new GeneralSecurityException(r.getErrors().toString());
        System.out.println("APK Signature Scheme v2/v3 verified");
        System.out.println("Certificate SHA-256 "+HexFormat.of().formatHex(
            MessageDigest.getInstance("SHA-256").digest(cert.getEncoded())));
        System.out.println("OpenSDK application signature "+HexFormat.of().formatHex(
            MessageDigest.getInstance("MD5").digest(cert.getEncoded())));
    }
}
