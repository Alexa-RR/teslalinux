package org.teslalinux.waze;

import android.atl.carhost.ATLAppSettingsProvider;
import android.content.Context;
import android.util.Log;
import java.lang.reflect.InvocationHandler;
import java.lang.reflect.InvocationTargetException;
import java.lang.reflect.Method;
import java.lang.reflect.Modifier;
import java.lang.reflect.Proxy;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

/**
 * teslalinux: Waze's recent locations (the places the driver searched for or drove to), looked
 * through and removed on the car page (the settings row "Recent locations").
 *
 * <p>On its phone the row opens Waze's history screen: Waze's native side hands it the driver's
 * address items, of which the screen lists the history ones (title and address), and each one's
 * menu removes it from Waze after a confirmation. This class asks Waze's native side for the items
 * as that screen does, sends them as a page of the settings tree, one row each with a remove
 * action carrying Waze's confirmation, and removes an item as Waze's menu does, then asks for the
 * list again. Driving to an item is left to the car page's own search and recents. Main thread
 * only; Waze's native side answers on the main thread, as to its screen.
 */
final class WazeRecents {
	private static final String TAG = "WazeRecents";

	private final JSONObject map;
	private final ClassLoader loader;
	private final Context context;
	private final Runnable changed;
	private final HashMap<String, Class<?>> classes = new HashMap<>();
	private JSONObject methods, strings;
	private int historyType;

	/* the history items, as Waze's native side last answered; null until it has */
	private List<Object> items;
	private boolean asking, closed;
	/* the rows sent, by path: the item each one is */
	private final HashMap<String, Object> itemOf = new HashMap<>();

	WazeRecents(JSONObject map, ClassLoader loader, Context context, Runnable changed) {
		this.map = map;
		this.loader = loader;
		this.context = context;
		this.changed = changed;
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
			if (!classes.get("callback").isInterface())
				throw new ClassNotFoundException(classes.get("callback").getName() + " is not an interface");
			unit();
			historyType = map.getInt("historyType");
			for (java.util.Iterator<String> it = strings.keys(); it.hasNext();) {
				String k = it.next();
				if (stringId(strings.getString(k)) == 0)
					throw new NoSuchFieldException("string " + strings.getString(k));
			}
			return true;
		} catch (JSONException | ReflectiveOperationException | LinkageError e) {
			Log.w(TAG, "the recent location names do not fit the installed Waze", e);
			return false;
		}
	}

	String rowId() {
		return map.optString("row");
	}

	boolean owns(String path) {
		return itemOf.containsKey(path);
	}

	/* a new reading of the tree */
	void beginTree() {
		itemOf.clear();
	}

	/*
	 * The row as a page of the driver's recent locations, in the order Waze lists them, each with
	 * Waze's remove; Waze's empty history as its own line. Until Waze's native side has answered,
	 * the page is sent loading and read again when it has.
	 */
	void fill(JSONObject j, String path) throws ReflectiveOperationException, JSONException {
		j.put("type", "PAGE");
		JSONArray rows = new JSONArray();
		if (items == null) {
			ask();
			j.put("loading", true);
		} else {
			int i = 0;
			for (Object item : items) {
				String id = (String)call(item, "item.id");
				String rowPath = path + ".item" + (i++) + (id != null ? "." + id : "");
				itemOf.put(rowPath, item);
				JSONObject r = new JSONObject().put("type", "CUSTOM").put("kind", "PLACE").put("id", id != null ? id : "item" + i)
				                   .put("path", rowPath).put("enabled", true).put("activatable", false);
				String title = (String)call(item, "item.title");
				String address = (String)call(item, "item.address");
				if (title != null && !title.isEmpty()) {
					r.put("title", title);
					if (address != null && !address.isEmpty() && !address.equals(title))
						r.put("subtitle", address);
				} else if (address != null) {
					r.put("title", address);
				}
				r.put("actions", new JSONArray().put(new JSONObject()
				    .put("id", "remove").put("title", text("remove"))
				    .put("confirm", new JSONObject()
				        .put("title", text("removeTitle"))
				        .put("message", text("removeMessage"))
				        .put("confirm", text("remove"))
				        .put("cancel", text("cancel")))));
				rows.put(r);
			}
			if (rows.length() == 0)
				rows.put(new JSONObject().put("type", "FREE_TEXT").put("id", "none").put("path", path + ".none")
				             .put("title", text("empty")).put("enabled", true));
		}
		j.put("children", rows);
	}

	/* an item's action from the page: its removal, as Waze's menu after its confirmation */
	void action(String path, String action) throws ReflectiveOperationException, ATLAppSettingsProvider.Refused {
		Object item = itemOf.get(path);
		if (item == null)
			throw new ATLAppSettingsProvider.Refused("This location is not there any more");
		if (!"remove".equals(action))
			throw new ATLAppSettingsProvider.Refused("Not an action of this location");
		Integer category = (Integer)call(item, "item.category");
		Object places = callStatic("koinRoot", "koinRoot.get", classes.get("places"));
		call(places, "places.erase", call(item, "item.id"), category != null ? category : 0, call(item, "item.title"),
		     callback(new Callback() {
			     @Override
			     public void done(Object result) {
				     Log.i(TAG, "a recent location was removed");
				     items = null; /* asked again, as Waze's screen does after a removal */
				     if (!closed)
					     changed.run();
			     }
		     }));
	}

	void close() {
		closed = true;
		itemOf.clear();
	}

	// ---- inside

	private interface Callback {
		void done(Object result);
	}

	/* Waze's Kotlin callback (one argument, returning Unit) for its native managers' answers */
	private Object callback(final Callback cb) throws ReflectiveOperationException {
		final Object unit = unit();
		final Class<?> iface = classes.get("callback");
		return Proxy.newProxyInstance(iface.getClassLoader(), new Class<?>[] {iface}, new InvocationHandler() {
			@Override
			public Object invoke(Object proxy, Method method, Object[] args) {
				switch (method.getName()) {
					case "hashCode":
						return System.identityHashCode(proxy);
					case "equals":
						return proxy == args[0];
					case "toString":
						return "teslalinux recent locations";
					default:
						break;
				}
				if (args != null && args.length == 1) {
					try {
						cb.done(args[0]);
					} catch (RuntimeException e) {
						Log.w(TAG, "Waze's answer", e);
					}
					return unit;
				}
				return null;
			}
		});
	}

	private Object unit() throws ReflectiveOperationException {
		JSONObject fields = map.optJSONObject("fields");
		if (fields == null)
			throw new NoSuchFieldException("unit.instance");
		java.lang.reflect.Field f = classes.get("unit").getDeclaredField(fields.optString("unit.instance"));
		f.setAccessible(true);
		return f.get(null);
	}

	/* the driver's address items from Waze's native side, as its history screen asks for them */
	private void ask() throws ReflectiveOperationException {
		if (asking)
			return;
		asking = true;
		Object manager = callStatic("koinRoot", "koinRoot.get", classes.get("addressItems"));
		call(manager, "addressItems.all", callback(new Callback() {
			@Override
			public void done(Object result) {
				asking = false;
				ArrayList<Object> history = new ArrayList<>();
				if (result instanceof Object[])
					for (Object item : (Object[])result) {
						try {
							if (item != null && (Integer)call(item, "item.type") == historyType)
								history.add(item);
						} catch (ReflectiveOperationException | RuntimeException e) {
							Log.w(TAG, "an address item", e);
						}
					}
				items = history;
				if (!closed)
					changed.run();
			}
		}));
	}

	private int stringId(String name) {
		return context.getResources().getIdentifier(name, "string", context.getPackageName());
	}

	/* a string of the map by its key, in Waze's language (Waze's own string provider, as its screen) */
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
		if (m == null || !Modifier.isStatic(m.getModifiers()))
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
