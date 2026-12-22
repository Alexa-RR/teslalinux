package org.teslalinux.waze;

import android.content.Context;
import android.net.Uri;
import android.util.Log;
import android.util.Patterns;
import java.lang.reflect.Field;
import java.lang.reflect.InvocationTargetException;
import java.lang.reflect.Method;
import java.util.HashMap;
import java.util.regex.Matcher;
import org.json.JSONException;
import org.json.JSONObject;

/**
 * teslalinux: the settings rows of Waze's that open a web page or hand a link to another app (Terms
 * of Use, Privacy Policy, About, Rate us, Invite a friend), sent with that page's address.
 *
 * <p>On its phone Waze opens these pages in its own browser screen, the store's page in the store,
 * and its invitation in the system's share sheet. The car page has none of these, and the driver
 * should not read a web page while driving: the rows are sent with the address Waze would open (read
 * from Waze's configuration at the time, as Waze does), the page's title in Waze's words and, for the
 * invitation, Waze's message, for the car page to show as an address and a code to open on a phone.
 */
final class WazeLinks {
	private static final String TAG = "WazeLinks";

	private final JSONObject map;
	private final ClassLoader loader;
	private final Context context;
	private final HashMap<String, Class<?>> classes = new HashMap<>();
	private JSONObject methods, rows;

	WazeLinks(JSONObject map, ClassLoader loader, Context context) {
		this.map = map;
		this.loader = loader;
		this.context = context;
	}

	boolean supported() {
		try {
			JSONObject c = map.getJSONObject("classes");
			for (java.util.Iterator<String> it = c.keys(); it.hasNext();) {
				String k = it.next();
				classes.put(k, Class.forName(c.getString(k), false, loader));
			}
			methods = map.getJSONObject("methods");
			for (java.util.Iterator<String> it = methods.keys(); it.hasNext();) {
				String k = it.next();
				Class<?> owner = classes.get(k.substring(0, k.indexOf('.')));
				if (owner == null)
					continue; /* found on the object at run time (the string provider's text) */
				if (findMethod(owner, methods.getString(k), -1) == null)
					throw new NoSuchMethodException(owner.getName() + "." + methods.getString(k) + " (" + k + ")");
			}
			rows = map.getJSONObject("rows");
			for (java.util.Iterator<String> it = rows.keys(); it.hasNext();) {
				JSONObject r = rows.getJSONObject(it.next());
				if (r.has("config"))
					configKey(r.getString("config"));
				for (String s : new String[] {"title", "message"})
					if (r.has(s) && stringId(r.getString(s)) == 0)
						throw new NoSuchFieldException("string " + r.getString(s));
			}
			return true;
		} catch (JSONException | ReflectiveOperationException | LinkageError e) {
			Log.w(TAG, "the link row names do not fit the installed Waze", e);
			return false;
		}
	}

	/* whether the node at PATH (its own path in Waze's tree) is one of these rows */
	boolean has(String path) {
		return path != null && rows.has(path);
	}

	/* the row with its page's address, the page's title and the invitation's message */
	void fill(JSONObject j, String path) throws ReflectiveOperationException, JSONException {
		JSONObject r = rows.getJSONObject(path);
		String url = null;
		if (r.has("config")) {
			Object cm = callStatic("configManager", "configManager.get");
			url = (String)call(cm, "configManager.read", configKey(r.getString("config")));
			String version = r.optString("version", null);
			if (url != null && !url.isEmpty() && version != null) {
				/* as Waze's About: its version in the address */
				String v;
				try {
					v = context.getPackageManager().getPackageInfo(context.getPackageName(), 0).versionName;
				} catch (android.content.pm.PackageManager.NameNotFoundException e) {
					throw new IllegalStateException("Waze's own package is not installed", e);
				}
				if (v != null)
					url = Uri.parse(url).buildUpon().appendQueryParameter(version, v).build().toString();
			}
		}
		if (url != null && url.startsWith("market://details?")) {
			/* a store link (Waze's Rate us), which the store app opens: the same store page's web address */
			url = "https://play.google.com/store/apps/details?" + url.substring("market://details?".length());
		}
		if (r.has("message")) {
			String message = text(r.getString("message"));
			if (message != null) {
				j.put("text", message);
				if (url == null) {
					/* the address in Waze's invitation (written without its scheme) */
					Matcher m = Patterns.WEB_URL.matcher(message);
					if (m.find()) {
						url = m.group();
						if (!url.startsWith("http://") && !url.startsWith("https://"))
							url = "https://" + url;
					}
				}
			}
		}
		if (url == null || url.isEmpty() || !(url.startsWith("https://") || url.startsWith("http://")))
			throw new IllegalStateException("no web address for " + path);
		j.put("type", "CUSTOM").put("kind", "LINK").put("url", url).put("activatable", false);
		if (r.has("title")) {
			String t = text(r.getString("title"));
			if (t != null)
				j.put("pageTitle", t);
		}
	}

	// ---- inside

	private Object configKey(String name) throws ReflectiveOperationException {
		Field f = classes.get("configValues").getDeclaredField(name);
		f.setAccessible(true);
		return f.get(null);
	}

	private int stringId(String name) {
		return context.getResources().getIdentifier(name, "string", context.getPackageName());
	}

	/* a string by its resource name, in Waze's language (Waze's own string provider) */
	private String text(String name) {
		int id = stringId(name);
		if (id == 0)
			return null;
		try {
			Object provider = callStatic("strings", "strings.get");
			Method m = findMethod(provider.getClass(), methods.optString("text.get"), 2);
			if (m == null)
				throw new NoSuchMethodException("text.get");
			return (String)m.invoke(provider, id, new Object[0]);
		} catch (ReflectiveOperationException | RuntimeException e) {
			return context.getString(id);
		}
	}

	private Object callStatic(String role, String key, Object... args) throws ReflectiveOperationException {
		Method m = findMethod(classes.get(role), methods.optString(key), args.length);
		if (m == null)
			throw new NoSuchMethodException(key);
		return invoke(m, null, args);
	}

	private Object call(Object target, String key, Object... args) throws ReflectiveOperationException {
		Method m = findMethod(target.getClass(), methods.optString(key), args.length);
		if (m == null)
			throw new NoSuchMethodException(target.getClass().getName() + "." + methods.optString(key) + " (" + key + ")");
		return invoke(m, target, args);
	}

	private static Object invoke(Method m, Object target, Object[] args) throws ReflectiveOperationException {
		try {
			return m.invoke(target, args);
		} catch (InvocationTargetException e) {
			Throwable t = e.getCause();
			throw t instanceof RuntimeException ? (RuntimeException)t : new RuntimeException(t);
		}
	}

	private static Method findMethod(Class<?> c, String name, int params) {
		for (Class<?> k = c; k != null; k = k.getSuperclass()) {
			for (Method m : k.getDeclaredMethods())
				if (m.getName().equals(name) && (params < 0 || m.getParameterTypes().length == params) && !m.isBridge()) {
					m.setAccessible(true);
					return m;
				}
			for (Class<?> i : k.getInterfaces()) {
				Method m = findMethod(i, name, params);
				if (m != null)
					return m;
			}
		}
		return null;
	}
}
