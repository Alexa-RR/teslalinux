package org.teslalinux.platformtest;

import android.app.QueuedWork;
import android.atl.ATLLoadedApp;
import android.content.Context;
import android.content.SharedPreferences;
import android.content.res.Resources;
import android.os.Handler;
import android.os.Looper;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import android.system.Os;
import android.util.Base64;
import java.io.File;
import java.security.KeyStore;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.HashSet;
import java.util.List;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import javax.crypto.Cipher;
import javax.crypto.KeyGenerator;
import javax.crypto.SecretKey;
import javax.crypto.spec.GCMParameterSpec;

/**
 * SharedPreferences and the AndroidKeyStore across a power cut. run.sh runs the phases in separate
 * processes: "api" (listeners, apply() off the caller's thread, commit(), what waitToFinish()
 * guarantees), "save" (saves a sign-in the way an app does, then waits while run.sh copies the
 * file system's image: what a power cut would leave on the disk) and "after" (reads it from the copy).
 */
public class PrefsTest {
	static int passed, total;

	/* on a line of its own: ATL ends a log line with a newline and a NUL */
	static void check(String name, boolean ok, String detail) {
		total++;
		if (ok)
			passed++;
		System.out.println("\n" + (ok ? "PASS " : "FAIL ") + name + (ok ? "" : " (" + detail + ")"));
	}

	static Context context() {
		return new android.app.ContextImpl(Resources.getSystem(), ATLLoadedApp.getPrimaryApplication(), 0);
	}

	static void onMain(final Runnable r) throws Exception {
		final CountDownLatch done = new CountDownLatch(1);
		new Handler(Looper.getMainLooper()).post(new Runnable() {
			public void run() {
				r.run();
				done.countDown();
			}
		});
		if (!done.await(20, TimeUnit.SECONDS))
			throw new Exception("the main thread did not run it");
	}

	static void api() throws Exception {
		final Context ctx = context();
		final SharedPreferences prefs = ctx.getSharedPreferences("api", 0);
		final File file = ctx.getSharedPrefsFile("api");
		final List<String> keys = Collections.synchronizedList(new ArrayList<String>());
		final boolean[] offMain = new boolean[1];
		final SharedPreferences.OnSharedPreferenceChangeListener listener = new SharedPreferences.OnSharedPreferenceChangeListener() {
			public void onSharedPreferenceChanged(SharedPreferences p, String key) {
				keys.add(key);
				offMain[0] |= Looper.myLooper() != Looper.getMainLooper();
			}
		};
		prefs.registerOnSharedPreferenceChangeListener(listener);

		check("commit() is on file when it returns", prefs.edit().putString("a", "1").commit() && file.length() > 0, "length " + file.length());
		check("the file is the app's (0660)", (Os.stat(file.getPath()).st_mode & 0777) == 0660, Integer.toOctalString(Os.stat(file.getPath()).st_mode));
		onMain(new Runnable() { public void run() {} });
		check("a listener hears a commit from another thread, on the main thread", keys.equals(Arrays.asList("a")) && !offMain[0], keys + " off main " + offMain[0]);

		keys.clear();
		prefs.edit().putString("a", "1").commit();
		onMain(new Runnable() { public void run() {} });
		check("an unchanged value is no change", keys.isEmpty(), keys.toString());

		final long before = file.length();
		final long[] state = new long[2];
		onMain(new Runnable() {
			public void run() {
				for (int i = 0; i < 200; i++)
					prefs.edit().putInt("n", i).putString("long", "a longer value " + i).apply();
				state[0] = file.length();
				QueuedWork.waitToFinish();
				state[1] = file.length();
			}
		});
		check("apply() leaves the write to QueuedWork's thread", state[0] == before, before + " -> " + state[0]);
		check("waitToFinish() has applied values on file", state[1] > before && !QueuedWork.hasPendingWork(), before + " -> " + state[1]);
		check("the last applied value wins", new android.app.SharedPreferencesImpl(file, 0).getInt("n", -1) == 199, "");
		check("no backup is left", !new File(file.getPath() + ".bak").exists(), "");

		prefs.edit().putString("a", "2").apply();
		check("commit() after apply() keeps both", prefs.edit().putString("b", "3").commit(), "");
		SharedPreferences read = new android.app.SharedPreferencesImpl(file, 0);
		check("both values on file", "2".equals(read.getString("a", null)) && "3".equals(read.getString("b", null)), read.getAll().toString());

		prefs.edit().putString("b", null).commit();
		check("a null value removes the key", !prefs.contains("b"), "");

		onMain(new Runnable() { public void run() {} });
		keys.clear();
		prefs.edit().clear().putString("c", "4").commit();
		onMain(new Runnable() { public void run() {} });
		check("clear() is told as a null key (target R and later)", keys.equals(Arrays.asList(null, "c"))
		    || (ATLLoadedApp.getPrimaryApplication().pkg.applicationInfo.targetSdkVersion < 30 && keys.equals(Arrays.asList("c"))), keys.toString());
		prefs.unregisterOnSharedPreferenceChangeListener(listener);
		oneInstance(ctx);
		deleted(ctx);
		unreadableKey();
	}

	/* two instances of one file would write their own copies over each other's */
	static void oneInstance(final Context ctx) throws Exception {
		final java.util.concurrent.atomic.AtomicInteger bad = new java.util.concurrent.atomic.AtomicInteger();
		for (int round = 0; round < 200; round++) {
			final String name = "shared" + round;
			final CountDownLatch go = new CountDownLatch(1), done = new CountDownLatch(8);
			final java.util.Set<SharedPreferences> seen = Collections.newSetFromMap(new java.util.IdentityHashMap<SharedPreferences, Boolean>());
			for (int i = 0; i < 8; i++) {
				final Context c = i % 2 == 0 ? ctx : context();
				new Thread(new Runnable() {
					public void run() {
						try {
							go.await();
							SharedPreferences p = c.getSharedPreferences(name, 0);
							synchronized (seen) {
								seen.add(p);
							}
						} catch (Throwable t) {
							bad.incrementAndGet();
						}
						done.countDown();
					}
				}).start();
			}
			go.countDown();
			done.await();
			if (seen.size() != 1 || seen.contains(null))
				bad.incrementAndGet();
		}
		check("one SharedPreferences per file, whichever thread or context asks first", bad.get() == 0, bad + " of 200 rounds");
	}

	static void deleted(Context ctx) throws Exception {
		SharedPreferences p = ctx.getSharedPreferences("deleted", 0);
		p.edit().putString("a", "1").commit();
		File file = ctx.getSharedPrefsFile("deleted"), backup = new File(file.getPath() + ".bak");
		java.nio.file.Files.copy(file.toPath(), backup.toPath()); /* a write a power cut ended */
		check("deleteSharedPreferences() takes the backup too", ctx.deleteSharedPreferences("deleted") && !file.exists() && !backup.exists(), "left");
		SharedPreferences again = ctx.getSharedPreferences("deleted", 0);
		check("deleted preferences are empty and a new object", again != p && again.getAll().isEmpty(), again.getAll().toString());
	}

	static SecretKey newKey(String alias) throws Exception {
		KeyGenerator g = KeyGenerator.getInstance("AES", "AndroidKeyStore");
		g.init(new KeyGenParameterSpec.Builder(alias, KeyProperties.PURPOSE_ENCRYPT | KeyProperties.PURPOSE_DECRYPT)
		           .setBlockModes("GCM").setEncryptionPaddings("NoPadding").build());
		return g.generateKey();
	}

	/* a key file that cannot be read at the moment is not a missing key: nothing may take its place. Runs
	 * before the keystore's first use in this process, which reads the files. */
	static void unreadableKey() throws Exception {
		File dir = new File(System.getenv("ANDROID_APP_DATA_DIR"), "keystore"), file = new File(dir, "kept");
		dir.mkdirs();
		byte[] body = ("AES\n" + Base64.encodeToString(new byte[32], Base64.NO_WRAP) + "\n").getBytes("UTF-8");
		java.nio.file.Files.write(file.toPath(), body);
		Os.chmod(file.getPath(), 0);
		boolean refused = false;
		try {
			newKey("kept");
		} catch (Exception e) {
			refused = true;
		}
		boolean other = newKey("other") != null;
		Os.chmod(file.getPath(), 0600);
		check("a key that cannot be read is not replaced", refused && Arrays.equals(body, java.nio.file.Files.readAllBytes(file.toPath())), "refused " + refused);
		check("other keys are made meanwhile", other, "");
		KeyStore ks = KeyStore.getInstance("AndroidKeyStore");
		ks.load(null);
		check("it is there once it can be read", ks.containsAlias("kept"), "no key");
	}

	static final String TOKEN = "a sign-in token";

	/** a sign-in: a token, the same token encrypted with a new keystore key, and applied values */
	static void save() throws Exception {
		Context ctx = context();
		SharedPreferences plain = ctx.getSharedPreferences("signin", 0);
		plain.edit().putString("LoginToken", "an older token").commit();
		new ProcessBuilder("sync").start().waitFor();

		KeyGenerator g = KeyGenerator.getInstance("AES", "AndroidKeyStore");
		g.init(new KeyGenParameterSpec.Builder("signin", KeyProperties.PURPOSE_ENCRYPT | KeyProperties.PURPOSE_DECRYPT)
		           .setBlockModes("GCM").setEncryptionPaddings("NoPadding").build());
		SecretKey key = g.generateKey();
		Cipher c = Cipher.getInstance("AES/GCM/NoPadding");
		c.init(Cipher.ENCRYPT_MODE, key);
		byte[] text = c.doFinal(TOKEN.getBytes("UTF-8"));

		plain.edit().putString("LoginToken", TOKEN).commit();
		ctx.getSharedPreferences("encrypted", 0).edit().putString("iv", Base64.encodeToString(c.getIV(), Base64.NO_WRAP))
		    .putString("token", Base64.encodeToString(text, Base64.NO_WRAP)).commit();
		ctx.getSharedPreferences("applied", 0).edit().putStringSet("set", new HashSet<>(Arrays.asList("x", "y"))).apply();
	}

	static void after() throws Exception {
		Context ctx = context();
		String token = ctx.getSharedPreferences("signin", 0).getString("LoginToken", null);
		check("the committed token is there", TOKEN.equals(token), "read " + token);
		KeyStore ks = KeyStore.getInstance("AndroidKeyStore");
		ks.load(null);
		SecretKey key = (SecretKey) ks.getKey("signin", null);
		check("the keystore key is there", key != null, "no key");
		SharedPreferences e = ctx.getSharedPreferences("encrypted", 0);
		String decrypted = null;
		if (key != null && e.contains("token")) {
			Cipher c = Cipher.getInstance("AES/GCM/NoPadding");
			c.init(Cipher.DECRYPT_MODE, key, new GCMParameterSpec(128, Base64.decode(e.getString("iv", ""), Base64.NO_WRAP)));
			decrypted = new String(c.doFinal(Base64.decode(e.getString("token", ""), Base64.NO_WRAP)), "UTF-8");
		}
		check("the encrypted token decrypts", TOKEN.equals(decrypted), "read " + decrypted);
		check("the applied values are there", ctx.getSharedPreferences("applied", 0).getStringSet("set", new HashSet<String>()).size() == 2, "missing");
	}

	public static void main(final String[] args) throws Exception {
		System.loadLibrary("translation_layer_main");
		Looper.prepareMainLooper();
		new Thread(new Runnable() {
			public void run() {
				try {
					switch (args[0]) {
						case "api": api(); break;
						case "save":
							save();
							System.out.println("\nSAVED");
							System.out.flush();
							while (true)
								Thread.sleep(1000); /* until run.sh kills it: no orderly exit */
						case "after": after(); break;
					}
				} catch (Throwable t) {
					t.printStackTrace();
					check(args[0] + " ran to the end", false, t.toString());
				}
				System.out.println("\nRESULT " + passed + "/" + total);
				System.out.flush();
				Runtime.getRuntime().halt(passed == total ? 0 : 1);
			}
		}).start();
		Looper.loop();
	}
}
