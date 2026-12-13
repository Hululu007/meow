package jvm;

import javax.crypto.Cipher;
import javax.crypto.CipherSpi;
import javax.crypto.NoSuchPaddingException;
import javax.crypto.ShortBufferException;
import java.nio.ByteBuffer;
import java.security.AlgorithmParameters;
import java.security.InvalidAlgorithmParameterException;
import java.security.InvalidKeyException;
import java.security.Key;
import java.security.NoSuchAlgorithmException;
import java.security.Provider;
import java.security.SecureRandom;
import java.security.Security;
import java.security.spec.AlgorithmParameterSpec;

/**
 * JVM 兼容 Android 的 {@code AES/CBC/PKCS7Padding}。
 *
 * <p>SunJCE 只认 PKCS5Padding；AES 的块长固定 16 字节，PKCS5 与 PKCS7 在 AES 上等价。
 * 部分 Guard 载荷直接写死 PKCS7Padding，不补这个别名会在 JVM 上抛
 * {@code NoSuchAlgorithmException}。
 */
public final class Pkcs7Compat {

    private static volatile boolean installed;

    private Pkcs7Compat() {
    }

    public static synchronized void install() {
        if (installed) return;
        installed = true;
        try {
            Provider p = new Provider("MeowJCE", "1.0", "Meow JVM crypto compatibility") {
            };
            p.put("Cipher.AES/CBC/PKCS7Padding", "jvm.Pkcs7Compat$AesCbcPkcs7");
            Security.addProvider(p);
        } catch (Throwable ignored) {
        }
    }

    public static final class AesCbcPkcs7 extends CipherSpi {

        private final Cipher delegate;

        public AesCbcPkcs7() {
            try {
                delegate = Cipher.getInstance("AES/CBC/PKCS5Padding");
            } catch (Exception e) {
                throw new IllegalStateException(e);
            }
        }

        @Override
        protected void engineSetMode(String mode) throws NoSuchAlgorithmException {
            // 固定 AES/CBC；外层 transformation 已由 provider 映射
        }

        @Override
        protected void engineSetPadding(String padding) throws NoSuchPaddingException {
            // 固定 PKCS5（AES 上等价于 PKCS7）
        }

        @Override
        protected int engineGetBlockSize() {
            return delegate.getBlockSize();
        }

        @Override
        protected int engineGetOutputSize(int inputLen) {
            return delegate.getOutputSize(inputLen);
        }

        @Override
        protected byte[] engineGetIV() {
            return delegate.getIV();
        }

        @Override
        protected AlgorithmParameters engineGetParameters() {
            return delegate.getParameters();
        }

        @Override
        protected void engineInit(int opmode, Key key, SecureRandom random) throws InvalidKeyException {
            delegate.init(opmode, key, random);
        }

        @Override
        protected void engineInit(int opmode, Key key, AlgorithmParameterSpec params, SecureRandom random)
                throws InvalidKeyException, InvalidAlgorithmParameterException {
            delegate.init(opmode, key, params, random);
        }

        @Override
        protected void engineInit(int opmode, Key key, AlgorithmParameters params, SecureRandom random)
                throws InvalidKeyException, InvalidAlgorithmParameterException {
            delegate.init(opmode, key, params, random);
        }

        @Override
        protected byte[] engineUpdate(byte[] input, int inputOffset, int inputLen) {
            return delegate.update(input, inputOffset, inputLen);
        }

        @Override
        protected int engineUpdate(byte[] input, int inputOffset, int inputLen, byte[] output, int outputOffset)
                throws ShortBufferException {
            return delegate.update(input, inputOffset, inputLen, output, outputOffset);
        }

        @Override
        protected int engineUpdate(ByteBuffer input, ByteBuffer output) throws ShortBufferException {
            return delegate.update(input, output);
        }

        @Override
        protected byte[] engineDoFinal(byte[] input, int inputOffset, int inputLen)
                throws IllegalStateException, javax.crypto.BadPaddingException, javax.crypto.IllegalBlockSizeException {
            return delegate.doFinal(input, inputOffset, inputLen);
        }

        @Override
        protected int engineDoFinal(byte[] input, int inputOffset, int inputLen, byte[] output, int outputOffset)
                throws ShortBufferException, IllegalStateException, javax.crypto.BadPaddingException,
                javax.crypto.IllegalBlockSizeException {
            return delegate.doFinal(input, inputOffset, inputLen, output, outputOffset);
        }

        @Override
        protected int engineDoFinal(ByteBuffer input, ByteBuffer output)
                throws ShortBufferException, IllegalStateException, javax.crypto.BadPaddingException,
                javax.crypto.IllegalBlockSizeException {
            return delegate.doFinal(input, output);
        }
    }
}
