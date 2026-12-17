import java.io.InputStream;
import java.security.CodeSigner;
import java.security.GeneralSecurityException;
import java.security.MessageDigest;
import java.util.HexFormat;
import java.util.jar.JarFile;

/** Read the exact signed catalogue descriptor. The repository pin is checked by the caller. */
public final class VerifyIndex {
    public static void main(String[] args) throws Exception {
        try (JarFile jar=new JarFile(args[0],true)) {
            var entry=jar.getJarEntry("entry.json");
            if (entry==null || entry.getSize()<1 || entry.getSize()>524288)
                throw new GeneralSecurityException("Invalid index descriptor");
            byte[] json;
            try (InputStream in=jar.getInputStream(entry)) {
                json=in.readNBytes(524289);
            }
            // JarFile verifies the manifest signature and the entry digest at EOF.
            CodeSigner[] signers=entry.getCodeSigners();
            if (json.length!=entry.getSize() || signers==null || signers.length!=1)
                throw new GeneralSecurityException("Unsigned index");
            var cert=signers[0].getSignerCertPath().getCertificates().get(0);
            System.out.println(HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(cert.getEncoded())));
            System.out.write(json);
        }
    }
}
