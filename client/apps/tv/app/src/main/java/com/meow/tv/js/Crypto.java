package com.meow.tv.js;

import android.util.Base64;

import java.io.ByteArrayOutputStream;
import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.security.Key;
import java.security.KeyFactory;
import java.security.MessageDigest;
import java.security.interfaces.RSAKey;
import java.security.spec.MGF1ParameterSpec;
import java.security.spec.PKCS8EncodedKeySpec;
import java.security.spec.X509EncodedKeySpec;
import java.util.Arrays;

import javax.crypto.Cipher;
import javax.crypto.spec.GCMParameterSpec;
import javax.crypto.spec.IvParameterSpec;
import javax.crypto.spec.OAEPParameterSpec;
import javax.crypto.spec.PSource;
import javax.crypto.spec.SecretKeySpec;

/**
 * Fongmi / TVBox 的加密全局（`md5X` / `aesX` / `desX` / `rsaX`）。
 *
 * <p>直接移植自 `research/upstream/Fongmi-TV/catvod/.../utils/Crypto.java`
 * （282 行）。只保留这四个入口和它们的辅助方法，删掉文件哈希/随机串等
 * 与 JS 全局无关的部分。语义（key 补零、2-key 3DES 扩展、GCM 的 hex key/iv、
 * RSA 分块与 NoPadding 左补零）都照上游，不要在这里“顺手优化”。
 *
 * <p>只用 JDK crypto：TV 不需要 bcprov（`server/host/libs/bcprov.jar` 是
 * JVM 侧的事）。Node 端 `host.js` 用 node:crypto 实现同一组签名，
 * 两端用 `server/drpy/tests/compat.test.mjs` 的向量对拍。
 */
public final class Crypto {

    private static final String MD5 = "MD5";
    private static final int GCM_TAG_SIZE = 16;
    private static final int AES_BLOCK_SIZE = 16;
    private static final int DES_BLOCK_SIZE = 8;
    private static final int DES_EDE_TWO_KEY_SIZE = 16;
    private static final int DES_EDE_THREE_KEY_SIZE = 24;
    private static final char[] HEX = "0123456789abcdef".toCharArray();
    private static final OAEPParameterSpec OAEP_SHA1_PARAMETERS =
            new OAEPParameterSpec("SHA-1", "MGF1", MGF1ParameterSpec.SHA1, PSource.PSpecified.DEFAULT);

    private Crypto() {
    }

    public static String md5(String value) {
        if (value == null) return "";
        try {
            return toHex(MessageDigest.getInstance(MD5).digest(value.getBytes(StandardCharsets.UTF_8)));
        } catch (Exception e) {
            return "";
        }
    }

    public static String aes(String mode, boolean encrypt, String input, boolean inputBase64, String key, String iv, boolean outputBase64) {
        try {
            if (mode.contains("GCM")) return aesGcm(encrypt, input, inputBase64, key, iv, outputBase64);
            byte[] keyBytes = padParameter(key.getBytes(StandardCharsets.UTF_8), AES_BLOCK_SIZE);
            byte[] ivBytes = getIv(iv, AES_BLOCK_SIZE);
            Cipher cipher = newCipher(getAesTransformation(mode), "AES", encrypt, keyBytes, ivBytes);
            return encode(cipher.doFinal(decode(input, inputBase64)), outputBase64);
        } catch (Exception e) {
            return "";
        }
    }

    public static String des(String mode, boolean encrypt, String input, boolean inputBase64, String key, String iv, boolean outputBase64) {
        try {
            byte[] keyBytes = getDesEdeKey(key);
            byte[] ivBytes = getIv(iv, DES_BLOCK_SIZE);
            Cipher cipher = newCipher(getDesTransformation(mode), "DESede", encrypt, keyBytes, ivBytes);
            return encode(cipher.doFinal(decode(input, inputBase64)), outputBase64);
        } catch (Exception e) {
            return "";
        }
    }

    public static String rsa(String mode, boolean publicKey, boolean encrypt, String input, boolean inputBase64, String key, boolean outputBase64) {
        try {
            Key rsaKey = generateRsaKey(publicKey, key);
            RsaMode rsaMode = RsaMode.from(mode);
            Cipher cipher = newRsaCipher(rsaMode, encrypt, rsaKey);
            byte[] output = transformRsa(cipher, rsaMode, encrypt, rsaKey, decode(input, inputBase64));
            return encode(output, outputBase64);
        } catch (Exception e) {
            return "";
        }
    }

    private static String aesGcm(boolean encrypt, String input, boolean inputBase64, String keyHex, String ivHex, boolean outputBase64) throws GeneralSecurityException {
        byte[] data = !encrypt && !inputBase64 ? fromHex(input) : decode(input, inputBase64);
        if (!encrypt && data.length < GCM_TAG_SIZE) return "";
        Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
        SecretKeySpec key = new SecretKeySpec(fromHex(keyHex), "AES");
        GCMParameterSpec params = new GCMParameterSpec(GCM_TAG_SIZE * Byte.SIZE, fromHex(ivHex));
        cipher.init(encrypt ? Cipher.ENCRYPT_MODE : Cipher.DECRYPT_MODE, key, params);
        byte[] output = cipher.doFinal(data);
        return encrypt && !outputBase64 ? toHex(output) : encode(output, outputBase64);
    }

    private static Cipher newCipher(String transformation, String algorithm, boolean encrypt, byte[] key, byte[] iv) throws GeneralSecurityException {
        if (iv == null && transformation.contains("/CBC/")) throw new GeneralSecurityException("IV is required for CBC mode");
        Cipher cipher = Cipher.getInstance(transformation);
        SecretKeySpec keySpec = new SecretKeySpec(key, algorithm);
        int operation = encrypt ? Cipher.ENCRYPT_MODE : Cipher.DECRYPT_MODE;
        if (iv == null) cipher.init(operation, keySpec);
        else cipher.init(operation, keySpec, new IvParameterSpec(iv));
        return cipher;
    }

    private static byte[] getIv(String iv, int blockSize) {
        if (iv == null || iv.isEmpty()) return null;
        return padParameter(iv.getBytes(StandardCharsets.UTF_8), blockSize);
    }

    private static String getAesTransformation(String mode) {
        if (mode.startsWith("AES/CBC")) return "AES/CBC/PKCS5Padding";
        if (mode.startsWith("AES/ECB")) return "AES/ECB/PKCS5Padding";
        return mode + "Padding";
    }

    private static String getDesTransformation(String mode) {
        return mode.startsWith("DESede/CBC") ? "DESede/CBC/PKCS5Padding" : mode + "Padding";
    }

    private static byte[] getDesEdeKey(String key) {
        byte[] bytes = padParameter(key.getBytes(StandardCharsets.UTF_8), DES_EDE_TWO_KEY_SIZE);
        if (bytes.length != DES_EDE_TWO_KEY_SIZE) return bytes;
        byte[] expanded = Arrays.copyOf(bytes, DES_EDE_THREE_KEY_SIZE);
        System.arraycopy(bytes, 0, expanded, DES_EDE_TWO_KEY_SIZE, DES_BLOCK_SIZE);
        return expanded;
    }

    private static byte[] padParameter(byte[] value, int minLength) {
        return value.length < minLength ? Arrays.copyOf(value, minLength) : value;
    }

    private static Key generateRsaKey(boolean publicKey, String value) throws GeneralSecurityException {
        String begin = publicKey ? "-----BEGIN PUBLIC KEY-----" : "-----BEGIN PRIVATE KEY-----";
        String end = publicKey ? "-----END PUBLIC KEY-----" : "-----END PRIVATE KEY-----";
        String key = value.replace("\r", "").replace("\n", "").replace(begin, "").replace(end, "");
        KeyFactory factory = KeyFactory.getInstance("RSA");
        byte[] bytes = Base64.decode(key, Base64.DEFAULT);
        return publicKey ? factory.generatePublic(new X509EncodedKeySpec(bytes)) : factory.generatePrivate(new PKCS8EncodedKeySpec(bytes));
    }

    private static Cipher newRsaCipher(RsaMode mode, boolean encrypt, Key key) throws GeneralSecurityException {
        Cipher cipher = Cipher.getInstance(mode.transformation);
        int operation = encrypt ? Cipher.ENCRYPT_MODE : Cipher.DECRYPT_MODE;
        if (mode == RsaMode.OAEP_SHA1) cipher.init(operation, key, OAEP_SHA1_PARAMETERS);
        else cipher.init(operation, key);
        return cipher;
    }

    private static byte[] transformRsa(Cipher cipher, RsaMode mode, boolean encrypt, Key key, byte[] input) throws GeneralSecurityException {
        if (input.length == 0) return input;
        int rsaBlockSize = getRsaBlockSize(key);
        int inputBlockSize = encrypt ? rsaBlockSize - mode.paddingOverhead : rsaBlockSize;
        ByteArrayOutputStream output = new ByteArrayOutputStream();
        for (int offset = 0; offset < input.length; offset += inputBlockSize) {
            int length = Math.min(inputBlockSize, input.length - offset);
            byte[] block = transformRsaBlock(cipher, mode, input, offset, length, rsaBlockSize);
            output.write(block, 0, block.length);
        }
        return output.toByteArray();
    }

    private static byte[] transformRsaBlock(Cipher cipher, RsaMode mode, byte[] input, int offset, int length, int blockSize) throws GeneralSecurityException {
        if (mode != RsaMode.NO_PADDING || length == blockSize) return cipher.doFinal(input, offset, length);
        byte[] padded = new byte[blockSize];
        System.arraycopy(input, offset, padded, blockSize - length, length);
        return cipher.doFinal(padded);
    }

    private static int getRsaBlockSize(Key key) throws GeneralSecurityException {
        if (!(key instanceof RSAKey rsaKey)) throw new GeneralSecurityException("Invalid RSA key");
        return (rsaKey.getModulus().bitLength() + 7) / 8;
    }

    private static byte[] decode(String input, boolean base64) {
        return base64 ? Base64.decode(input.replace('_', '/').replace('-', '+'), Base64.DEFAULT) : input.getBytes(StandardCharsets.UTF_8);
    }

    private static String encode(byte[] output, boolean base64) {
        return base64 ? Base64.encodeToString(output, Base64.NO_WRAP) : new String(output, StandardCharsets.UTF_8);
    }

    private static String toHex(byte[] bytes) {
        char[] result = new char[bytes.length * 2];
        for (int index = 0; index < bytes.length; index++) {
            int value = bytes[index] & 0xff;
            result[index * 2] = HEX[value >>> 4];
            result[index * 2 + 1] = HEX[value & 0x0f];
        }
        return new String(result);
    }

    private static byte[] fromHex(String value) {
        if (value == null || (value.length() & 1) != 0) throw new IllegalArgumentException("Invalid hex");
        byte[] result = new byte[value.length() / 2];
        for (int i = 0; i < result.length; i++) {
            int high = Character.digit(value.charAt(i * 2), 16);
            int low = Character.digit(value.charAt(i * 2 + 1), 16);
            if (high < 0 || low < 0) throw new IllegalArgumentException("Invalid hex");
            result[i] = (byte) ((high << 4) | low);
        }
        return result;
    }

    private enum RsaMode {
        PKCS1("RSA/ECB/PKCS1Padding", 11),
        NO_PADDING("RSA/ECB/NoPadding", 0),
        OAEP_SHA1("RSA/ECB/OAEPWithSHA-1AndMGF1Padding", 42);

        private final String transformation;
        private final int paddingOverhead;

        RsaMode(String transformation, int paddingOverhead) {
            this.transformation = transformation;
            this.paddingOverhead = paddingOverhead;
        }

        private static RsaMode from(String mode) throws GeneralSecurityException {
            return switch (mode) {
                case "RSA/PKCS1" -> PKCS1;
                case "RSA/None/NoPadding" -> NO_PADDING;
                case "RSA/None/OAEPPadding" -> OAEP_SHA1;
                default -> throw new GeneralSecurityException("Unsupported RSA mode: " + mode);
            };
        }
    }
}
