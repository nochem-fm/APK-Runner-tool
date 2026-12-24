package apkrun;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.math.BigInteger;
import java.security.*;
import java.security.cert.Certificate;
import java.security.cert.CertificateFactory;
import java.security.spec.AlgorithmParameterSpec;
import java.util.*;
import java.util.concurrent.ConcurrentHashMap;
import javax.crypto.KeyGeneratorSpi;
import javax.crypto.SecretKey;

/**
 * Android's "AndroidKeyStore" is a system service backed by secure hardware; the JVM has no such provider, so
 * KeyStore.getInstance("AndroidKeyStore") threw "AndroidKeyStore KeyStore not available" (openHAB: Application.onCreate,
 * every scenario; Readeck: KeyStoreException, F-Droid corpus 2026-12-21). This provider keeps keys in memory for the
 * JVM's lifetime: KeyStore, KeyGenerator (AES, HMAC) and KeyPairGenerator (RSA, EC) take Android's KeyGenParameterSpec
 * and store the key under its alias; a key pair gets a self-signed X.509 certificate, as on a phone. The keys are
 * ordinary software keys, so Cipher, Mac and Signature from the JDK work with them. No hardware protection, user
 * authentication or attestation is simulated.
 */
public final class JvmKeyStore extends Provider {
    static final Map<String, Object> KEYS = new ConcurrentHashMap<>();   // alias -> SecretKey or Pair
    static final Map<String, Date> CREATED = new ConcurrentHashMap<>();
    private static volatile boolean installed;

    static final class Pair { final PrivateKey priv; final Certificate cert; Pair(PrivateKey p, Certificate c) { priv = p; cert = c; } }

    JvmKeyStore() {
        super("AndroidKeyStore", "1.0", "apkrun: in-memory stand-in for Android's keystore");
        put("KeyStore.AndroidKeyStore", Store.class.getName());
        put("KeyGenerator.AES", Aes.class.getName());
        put("KeyGenerator.HmacSHA1", HmacSHA1.class.getName());
        put("KeyGenerator.HmacSHA224", HmacSHA224.class.getName());
        put("KeyGenerator.HmacSHA256", HmacSHA256.class.getName());
        put("KeyGenerator.HmacSHA384", HmacSHA384.class.getName());
        put("KeyGenerator.HmacSHA512", HmacSHA512.class.getName());
        put("KeyPairGenerator.RSA", Rsa.class.getName());
        put("KeyPairGenerator.EC", Ec.class.getName());
    }

    /** adds the provider once per JVM; safe to call from every start of the app */
    static synchronized void install() {
        if (installed || Security.getProvider("AndroidKeyStore") != null) { installed = true; return; }
        try { Security.addProvider(new JvmKeyStore()); installed = true; } catch (Throwable ignored) { }
    }

    // ---- KeyStore ----
    public static final class Store extends KeyStoreSpi {
        @Override public Key engineGetKey(String alias, char[] pw) {
            Object o = KEYS.get(alias);
            return o instanceof Pair ? ((Pair) o).priv : (Key) o;
        }
        @Override public Certificate[] engineGetCertificateChain(String alias) {
            Object o = KEYS.get(alias);
            return o instanceof Pair ? new Certificate[]{((Pair) o).cert} : null;
        }
        @Override public Certificate engineGetCertificate(String alias) {
            Object o = KEYS.get(alias);
            return o instanceof Pair ? ((Pair) o).cert : o instanceof Certificate ? (Certificate) o : null;
        }
        @Override public Date engineGetCreationDate(String alias) { return CREATED.get(alias); }
        @Override public void engineSetKeyEntry(String alias, Key key, char[] pw, Certificate[] chain) {
            if (key instanceof PrivateKey && chain != null && chain.length > 0) KEYS.put(alias, new Pair((PrivateKey) key, chain[0]));
            else KEYS.put(alias, key);
            CREATED.put(alias, new Date());
        }
        @Override public void engineSetKeyEntry(String alias, byte[] key, Certificate[] chain) throws KeyStoreException {
            throw new KeyStoreException("encoded keys are not supported by AndroidKeyStore");
        }
        @Override public void engineSetCertificateEntry(String alias, Certificate cert) { KEYS.put(alias, cert); CREATED.put(alias, new Date()); }
        @Override public void engineDeleteEntry(String alias) { KEYS.remove(alias); CREATED.remove(alias); }
        @Override public Enumeration<String> engineAliases() { return Collections.enumeration(new ArrayList<>(KEYS.keySet())); }
        @Override public boolean engineContainsAlias(String alias) { return KEYS.containsKey(alias); }
        @Override public int engineSize() { return KEYS.size(); }
        @Override public boolean engineIsKeyEntry(String alias) { Object o = KEYS.get(alias); return o instanceof Key || o instanceof Pair; }
        @Override public boolean engineIsCertificateEntry(String alias) { return KEYS.get(alias) instanceof Certificate; }
        @Override public String engineGetCertificateAlias(Certificate cert) {
            for (Map.Entry<String, Object> e : KEYS.entrySet())
                if (cert.equals(e.getValue()) || (e.getValue() instanceof Pair && cert.equals(((Pair) e.getValue()).cert))) return e.getKey();
            return null;
        }
        // Android's keystore takes no password: getEntry(alias, null) answers as a phone does
        @Override public KeyStore.Entry engineGetEntry(String alias, KeyStore.ProtectionParameter p) {
            Object o = KEYS.get(alias);
            if (o instanceof Pair) return new KeyStore.PrivateKeyEntry(((Pair) o).priv, new Certificate[]{((Pair) o).cert});
            if (o instanceof SecretKey) return new KeyStore.SecretKeyEntry((SecretKey) o);
            if (o instanceof Certificate) return new KeyStore.TrustedCertificateEntry((Certificate) o);
            return null;
        }
        @Override public void engineSetEntry(String alias, KeyStore.Entry e, KeyStore.ProtectionParameter p) throws KeyStoreException {
            if (e instanceof KeyStore.PrivateKeyEntry) engineSetKeyEntry(alias, ((KeyStore.PrivateKeyEntry) e).getPrivateKey(), null, ((KeyStore.PrivateKeyEntry) e).getCertificateChain());
            else if (e instanceof KeyStore.SecretKeyEntry) engineSetKeyEntry(alias, ((KeyStore.SecretKeyEntry) e).getSecretKey(), null, null);
            else if (e instanceof KeyStore.TrustedCertificateEntry) engineSetCertificateEntry(alias, ((KeyStore.TrustedCertificateEntry) e).getTrustedCertificate());
            else throw new KeyStoreException("unsupported entry " + e);
        }
        @Override public void engineStore(OutputStream out, char[] pw) { }
        @Override public void engineLoad(InputStream in, char[] pw) { }
        @Override public void engineLoad(KeyStore.LoadStoreParameter p) { }
    }

    /** alias and key size from Android's KeyGenParameterSpec, read by reflection (it is an android.* class) */
    static String alias(AlgorithmParameterSpec p) { return (String) call(p, "getKeystoreAlias"); }
    static int size(AlgorithmParameterSpec p) { Object o = call(p, "getKeySize"); return o instanceof Integer ? (Integer) o : -1; }
    static Object call(Object o, String m) {
        try { return o.getClass().getMethod(m).invoke(o); } catch (Exception e) { return null; }
    }

    // ---- KeyGenerator (AES, HMAC) ----
    public static final class Aes extends SecretGen { public Aes() { super("AES"); } }
    public static final class HmacSHA1 extends SecretGen { public HmacSHA1() { super("HmacSHA1"); } }
    public static final class HmacSHA224 extends SecretGen { public HmacSHA224() { super("HmacSHA224"); } }
    public static final class HmacSHA256 extends SecretGen { public HmacSHA256() { super("HmacSHA256"); } }
    public static final class HmacSHA384 extends SecretGen { public HmacSHA384() { super("HmacSHA384"); } }
    public static final class HmacSHA512 extends SecretGen { public HmacSHA512() { super("HmacSHA512"); } }

    public abstract static class SecretGen extends KeyGeneratorSpi {
        final String algo; String alias; int bits = -1; SecureRandom rnd = new SecureRandom();
        SecretGen(String algo) { this.algo = algo; }
        @Override protected void engineInit(SecureRandom r) { if (r != null) rnd = r; }
        @Override protected void engineInit(AlgorithmParameterSpec p, SecureRandom r) throws InvalidAlgorithmParameterException {
            alias = alias(p);
            if (alias == null) throw new InvalidAlgorithmParameterException("AndroidKeyStore needs a KeyGenParameterSpec");
            bits = size(p); if (r != null) rnd = r;
        }
        @Override protected void engineInit(int keysize, SecureRandom r) { bits = keysize; if (r != null) rnd = r; }
        @Override protected SecretKey engineGenerateKey() {
            try {
                String a = algo;
                javax.crypto.KeyGenerator g = javax.crypto.KeyGenerator.getInstance(a);
                if (bits > 0) g.init(bits, rnd); else if (a.equals("AES")) g.init(256, rnd); else g.init(rnd);
                SecretKey k = g.generateKey();
                if (alias != null) { KEYS.put(alias, k); CREATED.put(alias, new Date()); }
                return k;
            } catch (GeneralSecurityException e) { throw new ProviderException(e); }
        }
    }

    // ---- KeyPairGenerator (RSA, EC) ----
    public static final class Rsa extends PairGen { public Rsa() { super("RSA"); } }
    public static final class Ec extends PairGen { public Ec() { super("EC"); } }

    public abstract static class PairGen extends KeyPairGeneratorSpi {
        final String algo; String alias; int bits = -1; AlgorithmParameterSpec algoSpec; SecureRandom rnd = new SecureRandom();
        PairGen(String algo) { this.algo = algo; }
        @Override public void initialize(int keysize, SecureRandom r) { bits = keysize; if (r != null) rnd = r; }
        @Override public void initialize(AlgorithmParameterSpec p, SecureRandom r) throws InvalidAlgorithmParameterException {
            alias = alias(p);
            if (alias == null) throw new InvalidAlgorithmParameterException("AndroidKeyStore needs a KeyGenParameterSpec");
            bits = size(p); Object a = call(p, "getAlgorithmParameterSpec");
            algoSpec = a instanceof AlgorithmParameterSpec ? (AlgorithmParameterSpec) a : null;
            if (r != null) rnd = r;
        }
        @Override public KeyPair generateKeyPair() {
            try {
                KeyPairGenerator g = KeyPairGenerator.getInstance(algo);
                if (algoSpec != null) g.initialize(algoSpec, rnd);
                else if (algo.equals("EC")) g.initialize(new java.security.spec.ECGenParameterSpec(bits == 384 ? "secp384r1" : bits == 521 ? "secp521r1" : "secp256r1"), rnd);
                else g.initialize(bits > 0 ? bits : 2048, rnd);
                KeyPair kp = g.generateKeyPair();
                if (alias != null) { KEYS.put(alias, new Pair(kp.getPrivate(), selfSigned(kp, alias))); CREATED.put(alias, new Date()); }
                return kp;
            } catch (GeneralSecurityException e) { throw new ProviderException(e); }
        }
    }

    /** a minimal self-signed X.509 v1 certificate, "CN=<alias>", as Android gives every key pair it generates */
    static Certificate selfSigned(KeyPair kp, String alias) throws GeneralSecurityException {
        boolean ec = kp.getPrivate().getAlgorithm().equals("EC");
        String sigAlg = ec ? "SHA256withECDSA" : "SHA256withRSA";
        byte[] algId = ec ? der(0x30, oid(new int[]{1, 2, 840, 10045, 4, 3, 2}))
                          : der(0x30, cat(oid(new int[]{1, 2, 840, 113549, 1, 1, 11}), new byte[]{5, 0}));
        byte[] name = der(0x30, der(0x31, der(0x30, cat(oid(new int[]{2, 5, 4, 3}), der(0x0c, ("fake " + alias).getBytes(java.nio.charset.StandardCharsets.UTF_8))))));
        byte[] validity = der(0x30, cat(der(0x17, "200101000000Z".getBytes()), der(0x17, "491231235959Z".getBytes())));
        byte[] serial = der(0x02, BigInteger.valueOf(Math.abs(alias.hashCode()) + 1L).toByteArray());
        byte[] tbs = der(0x30, cat(serial, algId, name, validity, name, kp.getPublic().getEncoded()));
        Signature s = Signature.getInstance(sigAlg);
        s.initSign(kp.getPrivate()); s.update(tbs);
        byte[] sig = s.sign();
        byte[] bits = new byte[sig.length + 1]; System.arraycopy(sig, 0, bits, 1, sig.length);
        byte[] cert = der(0x30, cat(tbs, algId, der(0x03, bits)));
        return CertificateFactory.getInstance("X.509").generateCertificate(new java.io.ByteArrayInputStream(cert));
    }

    static byte[] der(int tag, byte[] body) {
        ByteArrayOutputStream o = new ByteArrayOutputStream();
        o.write(tag);
        int n = body.length;
        if (n < 128) o.write(n);
        else { byte[] l = BigInteger.valueOf(n).toByteArray(); int st = l[0] == 0 ? 1 : 0; o.write(0x80 | (l.length - st)); o.write(l, st, l.length - st); }
        o.write(body, 0, body.length);
        return o.toByteArray();
    }

    static byte[] oid(int[] parts) {
        ByteArrayOutputStream o = new ByteArrayOutputStream();
        o.write(parts[0] * 40 + parts[1]);
        for (int i = 2; i < parts.length; i++) {
            int v = parts[i]; byte[] tmp = new byte[5]; int k = 0;
            do { tmp[k++] = (byte) (v & 0x7f); v >>>= 7; } while (v != 0);
            for (int j = k - 1; j >= 0; j--) o.write(tmp[j] | (j > 0 ? 0x80 : 0));
        }
        return der(0x06, o.toByteArray());
    }

    static byte[] cat(byte[]... parts) {
        ByteArrayOutputStream o = new ByteArrayOutputStream();
        for (byte[] p : parts) o.write(p, 0, p.length);
        return o.toByteArray();
    }
}
