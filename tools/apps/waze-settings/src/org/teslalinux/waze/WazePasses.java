package org.teslalinux.waze;

import android.atl.carhost.ATLAppSettingsProvider;
import android.content.Context;
import android.os.Handler;
import android.os.Looper;
import android.util.Log;
import java.lang.reflect.Field;
import java.lang.reflect.InvocationTargetException;
import java.lang.reflect.Method;
import java.lang.reflect.Modifier;
import java.util.ArrayList;
import java.util.Collections;
import java.util.Comparator;
import java.util.HashMap;
import java.util.List;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

/**
 * teslalinux: Waze's toll and HOV passes, set on the car page (the settings row "Toll and HOV
 * passes").
 *
 * <p>On its phone the row opens a screen of Waze's own: the passes the driver owns (each removed
 * after a confirmation), the passes of the driver's area not owned yet (each added with a tap), and
 * a searchable list of every pass Waze knows with a switch each. The passes Waze knows come from its
 * native side (an id and a name each); the owned ones and the area's are two of Waze's configuration
 * values, lists of ids joined by "|". The screen changes the owned list and, when it closes after a
 * change, asks Waze to compute the route again, since passes change which roads a route may take.
 *
 * <p>This class sends that screen as a page of the settings tree with the same sections, each pass a
 * switch, and changes the same configuration value as Waze's screen. The route is computed again
 * once the driver has stopped changing passes for a moment (the car page has no screen of Waze's to
 * close), and when the tree is closed after a change. Main thread only, as Waze's screen.
 */
final class WazePasses {
	private static final String TAG = "WazePasses";
	/** how long after the last change the route is computed again (Waze: when its screen closes) */
	private static final long REROUTE_AFTER_MS = 4000;

	/** the adapter's icons: a channel icon id for one of Waze's drawables */
	interface Icons {
		int icon(int drawableRes);
	}

	private final JSONObject map;
	private final ClassLoader loader;
	private final Context context;
	private final Icons icons;
	private final Handler main = new Handler(Looper.getMainLooper());
	private final HashMap<String, Class<?>> classes = new HashMap<>();
	private JSONObject methods, fields, strings;
	private Object activeKey, areaKey;
	private int passIcon;

	/* the switches sent, by path: the pass each one is */
	private final HashMap<String, String> passOf = new HashMap<>();
	private boolean changedSinceReroute, closed;
	/* the path of the row sent as the page in this reading of the tree */
	private String firstPath, firstSubtitle;

	WazePasses(JSONObject map, ClassLoader loader, Context context, Icons icons) {
		this.map = map;
		this.loader = loader;
		this.context = context;
		this.icons = icons;
	}

	boolean supported() {
		try {
			JSONObject c = map.getJSONObject("classes");
			for (java.util.Iterator<String> it = c.keys(); it.hasNext();) {
				String k = it.next();
				classes.put(k, Class.forName(c.getString(k), false, loader));
			}
			methods = map.getJSONObject("methods");
			fields = map.getJSONObject("fields");
			strings = map.getJSONObject("strings");
			for (java.util.Iterator<String> it = methods.keys(); it.hasNext();) {
				String k = it.next();
				Class<?> owner = classes.get(k.substring(0, k.indexOf('.')));
				if (owner == null)
					continue; /* found on the object at run time (the string provider's text) */
				if (findMethod(owner, methods.getString(k), -1) == null)
					throw new NoSuchMethodException(methods.getString(k) + " (" + k + ")");
			}
			for (String k : new String[] {"pass.id", "pass.name"})
				classes.get("pass").getDeclaredField(fields.getString(k));
			activeKey = staticField("configValues", fields.getString("configValues.owned"));
			areaKey = staticField("configValues", fields.getString("configValues.area"));
			staticField("nativeManager", fields.getString("nativeManager.ready"));
			for (java.util.Iterator<String> it = strings.keys(); it.hasNext();) {
				String k = it.next();
				if (stringId(strings.getString(k)) == 0)
					throw new NoSuchFieldException("string " + strings.getString(k));
			}
			passIcon = map.getInt("passIcon");
			context.getResources().getResourceEntryName(passIcon); /* throws when it is not Waze's */
			return true;
		} catch (JSONException | ReflectiveOperationException | LinkageError | RuntimeException e) {
			Log.w(TAG, "the pass names do not fit the installed Waze", e);
			return false;
		}
	}

	String rowId() {
		return map.optString("row");
	}

	/* a path sent by fill(): one of the pass switches */
	boolean owns(String path) {
		return passOf.containsKey(path);
	}

	/* a new reading of the tree: the next row filled is the page again */
	void beginTree() {
		firstPath = null;
		firstSubtitle = null;
		passOf.clear();
	}

	/*
	 * The row as a page with the sections of Waze's screen: the passes owned, then the area's not
	 * owned (each with Waze's line for an empty section), then all of Waze's passes on a page of
	 * their own, searchable, sorted by name as there. Waze's screen sorts its two sections by name too.
	 */
	void fill(JSONObject j, String path) throws ReflectiveOperationException, JSONException {
		/* Waze has the row in several places: the first one sent is the page, the others link to it
		 * (as a reference to a page is sent), so the thousand passes go once */
		if (firstPath != null && !firstPath.equals(path)) {
			j.put("type", "PAGE").put("link", firstPath).put("subtitle", firstSubtitle);
			return;
		}
		firstPath = path;
		List<String[]> all = allPasses();
		List<String> owned = ids(activeKey);
		List<String> area = ids(areaKey);
		/* the row's summary: the passes owned, as the row of a page of choices shows its choice */
		firstSubtitle = owned.isEmpty() ? null : names(owned, all);
		j.put("type", "PAGE");
		j.put("subtitle", firstSubtitle);
		JSONArray kids = new JSONArray();

		JSONArray ownedRows = new JSONArray();
		for (String id : sortedByName(owned, all)) {
			JSONObject t = pass(path + ".owned." + id, id, all, true);
			String name = nameOf(id, all);
			t.put("confirmOff", new JSONObject()
			                        .put("title", text("removeTitle", name))
			                        .put("message", text("removeMessage", name))
			                        .put("confirm", text("removeYes"))
			                        .put("cancel", text("removeNo")));
			ownedRows.put(t);
		}
		kids.put(section(path + ".owned", "owned", text("ownedTitle"), ownedRows, text("ownedNone")));

		ArrayList<String> areaOnly = new ArrayList<>();
		for (String id : area)
			if (!owned.contains(id))
				areaOnly.add(id);
		JSONArray areaRows = new JSONArray();
		for (String id : sortedByName(areaOnly, all))
			areaRows.put(pass(path + ".area." + id, id, all, false));
		kids.put(section(path + ".area", "area", text("areaTitle"), areaRows, text("areaNone")));

		/* Waze's list of all passes, which its own screen does not open when Waze knows none */
		if (!all.isEmpty()) {
			JSONObject page = new JSONObject().put("type", "PAGE").put("id", "all").put("path", path + ".all")
			                      .put("title", text("allTitle")).put("enabled", true);
			JSONArray rows = new JSONArray();
			rows.put(new JSONObject().put("type", "SEARCH_BAR").put("id", "search").put("path", path + ".all.search")
			             .put("hint", text("searchHint")).put("enabled", true));
			for (String[] p : all)
				rows.put(pass(path + ".all." + p[0], p[0], all, owned.contains(p[0])));
			page.put("children", rows);
			kids.put(page);
		}
		j.put("children", kids);
	}

	/* a switch of a pass: on when the driver owns it */
	void apply(String path, boolean on) throws ReflectiveOperationException, ATLAppSettingsProvider.Refused {
		String id = passOf.get(path);
		if (id == null)
			throw new ATLAppSettingsProvider.Refused("This pass is not there any more");
		List<String> owned = new ArrayList<>(ids(activeKey));
		if (owned.contains(id) == on)
			return;
		if (on)
			owned.add(id);
		else
			owned.remove(id);
		StringBuilder sb = new StringBuilder();
		for (String o : owned) {
			if (sb.length() > 0)
				sb.append('|');
			sb.append(o);
		}
		call(configManager(), "configManager.write", activeKey, sb.toString());
		Log.i(TAG, on ? "pass added" : "pass removed");
		changedSinceReroute = true;
		main.removeCallbacks(reroute);
		main.postDelayed(reroute, REROUTE_AFTER_MS);
	}

	void close() {
		closed = true;
		main.removeCallbacks(reroute);
		/* as Waze's screen when it closes after a change */
		if (changedSinceReroute)
			reroute.run();
		passOf.clear();
	}

	// ---- inside

	private final Runnable reroute = new Runnable() {
		@Override
		public void run() {
			if (!changedSinceReroute)
				return;
			changedSinceReroute = false;
			try {
				Object driveTo = callStatic("koinRoot", "koinRoot.get", classes.get("driveTo"));
				call(driveTo, "driveTo.reroute");
				Log.i(TAG, "the route is computed again with the passes");
			} catch (ReflectiveOperationException | RuntimeException e) {
				Log.w(TAG, "asking Waze to compute the route again", e);
			}
		}
	};

	private JSONObject section(String path, String id, String title, JSONArray rows, String none) throws JSONException {
		if (rows.length() == 0)
			rows.put(new JSONObject().put("type", "FREE_TEXT").put("id", "none").put("path", path + ".none")
			             .put("title", none).put("enabled", true));
		return new JSONObject().put("type", "GROUP").put("id", id).put("path", path).put("title", title)
		    .put("enabled", true).put("children", rows);
	}

	private JSONObject pass(String path, String id, List<String[]> all, boolean on) throws JSONException {
		passOf.put(path, id);
		JSONObject t = new JSONObject().put("type", "TOGGLE").put("id", id).put("path", path)
		                   .put("title", nameOf(id, all)).put("enabled", true).put("checked", on);
		int icon = icons.icon(passIcon);
		if (icon != 0)
			t.put("icon", icon);
		return t;
	}

	/* every pass Waze knows, as {id, name}, sorted by name (none until Waze's native side is up) */
	private List<String[]> allPasses() throws ReflectiveOperationException {
		ArrayList<String[]> out = new ArrayList<>();
		if (!(Boolean)staticField("nativeManager", fields.optString("nativeManager.ready")))
			return out;
		Object nm = callStatic("nativeManager", "nativeManager.get");
		Object[] passes = (Object[])call(nm, "nativeManager.passes");
		if (passes == null)
			return out;
		Field idf = field("pass", "pass.id"), namef = field("pass", "pass.name");
		for (Object p : passes) {
			Object id = idf.get(p), name = namef.get(p);
			if (id == null)
				continue;
			/* some of Waze's names start with spaces or a tab, which its list shows as a gap */
			String n = name != null ? name.toString().trim() : "";
			out.add(new String[] {id.toString(), n.isEmpty() ? id.toString() : n});
		}
		Collections.sort(out, new Comparator<String[]>() {
			@Override
			public int compare(String[] a, String[] b) {
				return a[1].compareTo(b[1]);
			}
		});
		return out;
	}

	/* the ids of one of Waze's pass lists (a configuration value, ids joined by "|") */
	private List<String> ids(Object key) throws ReflectiveOperationException {
		String v = (String)call(configManager(), "configManager.read", key);
		ArrayList<String> out = new ArrayList<>();
		if (v != null)
			for (String s : v.split("\\|"))
				if (!s.isEmpty() && !out.contains(s))
					out.add(s);
		return out;
	}

	/* a pass's name; its id when Waze knows no name for it (as Waze's screen) */
	private static String nameOf(String id, List<String[]> all) {
		for (String[] p : all)
			if (p[0].equals(id))
				return p[1];
		return id;
	}

	private static List<String> sortedByName(List<String> ids, final List<String[]> all) {
		ArrayList<String> out = new ArrayList<>(ids);
		Collections.sort(out, new Comparator<String>() {
			@Override
			public int compare(String a, String b) {
				return nameOf(a, all).compareTo(nameOf(b, all));
			}
		});
		return out;
	}

	private static String names(List<String> ids, List<String[]> all) {
		StringBuilder sb = new StringBuilder();
		for (String id : sortedByName(ids, all)) {
			if (sb.length() > 0)
				sb.append(", ");
			sb.append(nameOf(id, all));
		}
		return sb.toString();
	}

	private Object configManager() throws ReflectiveOperationException {
		return callStatic("configManager", "configManager.get");
	}

	private int stringId(String name) {
		return context.getResources().getIdentifier(name, "string", context.getPackageName());
	}

	/* a string of the map by its key, in Waze's language (Waze's own string provider, as its screen) */
	private String text(String key, Object... args) {
		int id = stringId(strings.optString(key));
		if (id == 0)
			return null;
		try {
			Object provider = callStatic("strings", "strings.get");
			Method m = findMethod(provider.getClass(), methods.optString("text.get"), 2);
			if (m == null)
				throw new NoSuchMethodException("text.get");
			return (String)m.invoke(provider, id, args);
		} catch (ReflectiveOperationException | RuntimeException e) {
			return context.getString(id, args);
		}
	}

	private Field field(String role, String key) throws ReflectiveOperationException {
		Field f = classes.get(role).getDeclaredField(fields.optString(key));
		f.setAccessible(true);
		return f;
	}

	private Object staticField(String role, String name) throws ReflectiveOperationException {
		Field f = classes.get(role).getDeclaredField(name);
		if (!Modifier.isStatic(f.getModifiers()))
			throw new NoSuchFieldException(name + " is not static");
		f.setAccessible(true);
		return f.get(null);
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
