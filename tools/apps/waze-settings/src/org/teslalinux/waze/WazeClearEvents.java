package org.teslalinux.waze;

import android.content.Context;
import android.util.Log;
import java.lang.reflect.Constructor;
import java.lang.reflect.InvocationTargetException;
import java.lang.reflect.Method;
import java.util.HashMap;
import org.json.JSONException;
import org.json.JSONObject;

/**
 * teslalinux: Waze's "Remove saved addresses" (the addresses Waze took from calendar events), on the
 * car page.
 *
 * <p>Waze's row asks "Are you sure?" and, on its confirmation, has its native side forget the events
 * it saved, on Waze's native thread, as Waze's row does. The row is sent activatable with that
 * confirmation in Waze's words; the page asks, and activates only on its confirmation.
 */
final class WazeClearEvents {
	private static final String TAG = "WazeClearEvents";

	private final JSONObject map;
	private final ClassLoader loader;
	private final Context context;
	private final HashMap<String, Class<?>> classes = new HashMap<>();
	private JSONObject methods, strings;

	WazeClearEvents(JSONObject map, ClassLoader loader, Context context) {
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
			strings = map.getJSONObject("strings");
			for (java.util.Iterator<String> it = methods.keys(); it.hasNext();) {
				String k = it.next();
				Class<?> owner = classes.get(k.substring(0, k.indexOf('.')));
				if (owner == null)
					continue; /* found on the object at run time (the string provider's text) */
				if (findMethod(owner, methods.getString(k), -1) == null)
					throw new NoSuchMethodException(owner.getName() + "." + methods.getString(k) + " (" + k + ")");
			}
			task(); /* Waze's native task class with its constructor */
			map.getInt("taskCase");
			for (java.util.Iterator<String> it = strings.keys(); it.hasNext();) {
				String k = it.next();
				if (stringId(strings.getString(k)) == 0)
					throw new NoSuchFieldException("string " + strings.getString(k));
			}
			return true;
		} catch (JSONException | ReflectiveOperationException | LinkageError e) {
			Log.w(TAG, "the saved address names do not fit the installed Waze", e);
			return false;
		}
	}

	String rowId() {
		return map.optString("row");
	}

	void fill(JSONObject j) throws JSONException {
		j.put("type", "CUSTOM").put("kind", "ACTION").put("activatable", true);
		j.put("confirm", new JSONObject()
		    .put("title", text("title"))
		    .put("message", text("message"))
		    .put("confirm", text("confirm"))
		    .put("cancel", text("cancel")));
	}

	/* as Waze's row after its confirmation: the events forgotten by Waze's native side */
	void activate() throws ReflectiveOperationException {
		Object nm = callStatic("nativeManager", "nativeManager.get");
		Object task = task().newInstance(nm, map.optInt("taskCase"));
		Method run = findMethod(classes.get("nativeManager"), methods.optString("nativeManager.run"), 2);
		if (run == null)
			throw new NoSuchMethodException("nativeManager.run");
		invoke(run, null, new Object[] {task, null});
		Log.i(TAG, "Waze's saved addresses are removed");
	}

	// ---- inside

	private Constructor<?> task() throws ReflectiveOperationException {
		for (Constructor<?> k : classes.get("task").getDeclaredConstructors()) {
			Class<?>[] p = k.getParameterTypes();
			if (p.length == 2 && p[0].isAssignableFrom(classes.get("nativeManager")) && p[1] == int.class) {
				k.setAccessible(true);
				return k;
			}
		}
		throw new NoSuchMethodException(classes.get("task").getName() + "(native manager, int)");
	}

	private int stringId(String name) {
		return context.getResources().getIdentifier(name, "string", context.getPackageName());
	}

	/* a string of the map by its key, in Waze's language (Waze's own string provider, as its row) */
	private String text(String key) {
		int id = stringId(strings.optString(key));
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
