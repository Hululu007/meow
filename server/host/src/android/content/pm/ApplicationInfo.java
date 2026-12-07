package android.content.pm;

/** JVM 宿主的最小 ApplicationInfo 桩（Guard 载荷查包信息时会拿它）。 */
public class ApplicationInfo {
    public String packageName = "";
    public String processName = "";
    public String sourceDir = "";
    public String dataDir = "";
    public String nativeLibraryDir = "";
    public int flags;
    public int targetSdkVersion = 34;
    public int minSdkVersion = 21;
    public android.os.Bundle metaData;
}
