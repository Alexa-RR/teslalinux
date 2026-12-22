package org.teslalinux.waze;

import android.atl.carhost.ATLAppSettingsProvider;
import android.content.Context;
import android.content.res.Configuration;
import android.content.res.Resources;
import android.graphics.drawable.Drawable;
import android.util.Log;
import android.view.ContextThemeWrapper;
import android.view.View;
import java.io.File;
import java.io.FileInputStream;
import java.io.IOException;
import java.lang.reflect.Field;
import java.lang.reflect.InvocationHandler;
import java.lang.reflect.InvocationTargetException;
import java.lang.reflect.Method;
import java.lang.reflect.Proxy;
import java.nio.charset.StandardCharsets;
import java.util.HashMap;
import java.util.IdentityHashMap;
import java.util.List;
import java.util.Map;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

/**
 * teslalinux: Waze's own settings, all of them, for the car page in the Car interface (ATL's
 * {@link ATLAppSettingsProvider}; docs/UPSTREAM-NOTES.md, "The app's whole settings tree").
 *
 * <p>Waze's phone settings screens draw a tree of setting nodes that its settings view model
 * builds: pages, groups, toggles, choices, selectors, a slider, text fields, each with Waze's own
 * title, icon and handler. This class gets that view model from Waze's dependency container the way
 * Waze's settings screen does (a container scope of the settings screen's kind, the view model made
 * by Waze's own factory with all its dependencies), without any of Waze's activities, walks the
 * tree as Waze's screens do (a page's open hook before its children are read, only the nodes Waze
 * shows), and applies a change through the node's own handler with the arguments Waze's rows pass
 * (a settings row view, the page the row is on), so Waze saves and uses it as after a tap on its
 * phone screen.
 *
 * <p>Waze's code is obfuscated and its names change with every build: the names come from a map
 * for the installed version (ATL_APP_SETTINGS_MAP, chosen by teslalinux's launcher from
 * tools/apps/waze-settings/maps; docs in tools/apps/waze-settings/README.md). Nothing of Waze is in
 * this class. {@link #supported} checks every name of the map against the installed code, and the
 * tree's root against the map's, so another version is reported as not supported instead of
 * misread.
 */
public final class WazeSettings extends ATLAppSettingsProvider {
	private static final String TAG = "WazeSettings";
	/** the icon size sent: Waze draws them at 40dp; the car page shows them at 30 CSS px on a 1.5x screen */
	private static final int ICON_PX = 60;
	/** the deepest tree walked (Waze's is six levels; references can loop) */
	private static final int MAX_DEPTH = 12;

	private JSONObject map;
	private String refTarget, closeHandlerField;
	private int pageSaveCode;
	/* Waze's email login; null when the map has no login names or they do not fit */
	private WazeLogin login;
	/* Waze's voices; null when the map has no voice names or they do not fit */
	private WazeVoice voice;
	/* Waze's toll and HOV passes; null when the map has no pass names or they do not fit */
	private WazePasses passes;
	/* Waze's car icons; null when the map has no car icon names or they do not fit */
	private WazeCars cars;
	/* Waze's recent locations; null when the map has no names for them or they do not fit */
	private WazeRecents recents;
	/* the rows that open a web page or hand a link to another app; null when the map has none or they do not fit */
	private WazeLinks links;
	/* Waze's "Remove saved addresses"; null when the map has no names for it or they do not fit */
	private WazeClearEvents clearEvents;
	private final Map<String, Class<?>> classes = new HashMap<>();
	private final Map<String, Method> methods = new HashMap<>();

	/* built on the first tree() */
	private Object viewModel;
	private Object scope;
	private Object registry;
	private Object repository;
	private Object lockService;
	private Context themed;
	private Object lifecycleOwner;
	private Object lifecycleRegistry;
	private Object navigator;
	/* pages whose open hook ran (Waze runs it when a page opens; some fill their children there) */
	private final IdentityHashMap<Object, Boolean> opened = new IdentityHashMap<>();
	private final IdentityHashMap<Object, Object> pageProxies = new IdentityHashMap<>();

	public WazeSettings() {
	}

	// ---- the map and the names in it

	@Override
	public boolean supported() {
		String path = System.getenv("ATL_APP_SETTINGS_MAP");
		if (path == null || path.isEmpty()) {
			Log.i(TAG, "no settings map for this Waze version (ATL_APP_SETTINGS_MAP)");
			return false;
		}
		try {
			map = new JSONObject(read(new File(path)));
			ClassLoader loader = host.context().getClassLoader();
			JSONObject c = map.getJSONObject("classes");
			for (java.util.Iterator<String> it = c.keys(); it.hasNext();) {
				String k = it.next();
				classes.put(k, Class.forName(c.getString(k), false, loader));
			}
			/* every method of the map, by its owner's role (the part before the dot) */
			JSONObject m = map.getJSONObject("methods");
			for (java.util.Iterator<String> it = m.keys(); it.hasNext();) {
				String k = it.next();
				Class<?> owner = ownerOf(k);
				if (owner == null)
					continue; /* an owner known only at run time (Koin's, the registry): checked when used */
				if (findMethod(owner, m.getString(k), -1) == null)
					throw new NoSuchMethodException(owner.getName() + "." + m.getString(k) + " (" + k + ")");
			}
			/* the version's own field names and close codes: no defaults, a map without them does not fit */
			JSONObject f = map.getJSONObject("fields");
			refTarget = f.getString("ref.target");
			closeHandlerField = f.getString("container.closeHandler");
			pageSaveCode = map.getJSONObject("codes").getInt("pageSave");
			/* Waze's email login, when the map names its flow and they fit; the settings work without it */
			JSONObject l = map.optJSONObject("login");
			if (l != null) {
				WazeLogin wl = new WazeLogin(l, loader, host.context(), new WazeLogin.Listener() {
					@Override
					public void loginChanged() {
						host.loginChanged();
					}

					@Override
					public void accountChanged() {
						/* the account rows of the tree follow the login */
						host.changed();
					}
				});
				login = wl.supported() ? wl : null;
			}
			/* Waze's voices for its "Current voice" row, when the map names its voice screen and they fit */
			JSONObject v = map.optJSONObject("voice");
			if (v != null) {
				WazeVoice wv = new WazeVoice(v, loader, host.context(), container, new Runnable() {
					@Override
					public void run() {
						host.changed();
					}
				});
				voice = wv.supported() ? wv : null;
			}
			/* Waze's toll and HOV passes for their row, when the map names them and they fit */
			JSONObject hov = map.optJSONObject("passes");
			if (hov != null) {
				WazePasses wp = new WazePasses(hov, loader, host.context(), new WazePasses.Icons() {
					@Override
					public int icon(int drawableRes) {
						return iconOfRes(drawableRes);
					}
				});
				passes = wp.supported() ? wp : null;
			}
			/* Waze's car icons for their row, when the map names their screen and they fit */
			JSONObject cj = map.optJSONObject("cars");
			if (cj != null) {
				WazeCars wc = new WazeCars(cj, loader, host.context(), container, new WazeCars.Icons() {
					@Override
					public int icon(android.graphics.drawable.BitmapDrawable picture, String key, int px) {
						return host.icon(picture, key, px);
					}
				}, new Runnable() {
					@Override
					public void run() {
						host.changed();
					}
				});
				cars = wc.supported() ? wc : null;
			}
			/* Waze's recent locations for their row, when the map names them and they fit */
			JSONObject rj = map.optJSONObject("recents");
			if (rj != null) {
				WazeRecents wr = new WazeRecents(rj, loader, host.context(), new Runnable() {
					@Override
					public void run() {
						host.changed();
					}
				});
				recents = wr.supported() ? wr : null;
			}
			/* the rows of web pages and links, sent with their addresses */
			JSONObject lj = map.optJSONObject("links");
			if (lj != null) {
				WazeLinks wl2 = new WazeLinks(lj, loader, host.context());
				links = wl2.supported() ? wl2 : null;
			}
			JSONObject ej = map.optJSONObject("clearEvents");
			if (ej != null) {
				WazeClearEvents we = new WazeClearEvents(ej, loader, host.context());
				clearEvents = we.supported() ? we : null;
			}
			return true;
		} catch (IOException | JSONException | ReflectiveOperationException | LinkageError e) {
			Log.w(TAG, "settings map " + path + " does not fit the installed Waze", e);
			return false;
		}
	}

	private static String read(File f) throws IOException {
		try (FileInputStream in = new FileInputStream(f)) {
			java.io.ByteArrayOutputStream out = new java.io.ByteArrayOutputStream();
			byte[] buf = new byte[8192];
			for (int n; (n = in.read(buf)) > 0;)
				out.write(buf, 0, n);
			return new String(out.toByteArray(), StandardCharsets.UTF_8);
		}
	}

	/* the class a method key belongs to: "node.title" -> classes.node; roles without a class in the map -> null */
	private Class<?> ownerOf(String key) {
		String role = key.substring(0, key.indexOf('.'));
		switch (role) {
			case "bool":
			case "value":
				return null; /* Waze's handler interfaces: found on the handler object */
			case "koin":
			case "scope":
			case "registry":
			case "repository":
				return null;
			default:
				return classes.get(role);
		}
	}

	private Class<?> cls(String role) {
		Class<?> c = classes.get(role);
		if (c == null)
			throw new IllegalStateException("no class " + role + " in the settings map");
		return c;
	}

	private String name(String key) {
		return map.optJSONObject("methods").optString(key, null);
	}

	/* a method by name (and parameter count, -1: any) in a class, its superclasses and interfaces */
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

	/* calls the method the map names for key on target, with these arguments */
	private Object call(Object target, String key, Object... args) throws ReflectiveOperationException {
		String n = name(key);
		if (n == null)
			throw new NoSuchMethodException("no method " + key + " in the settings map");
		String cacheKey = target.getClass().getName() + "#" + n + "/" + args.length;
		Method m = methods.get(cacheKey);
		if (m == null) {
			m = findMethod(target.getClass(), n, args.length);
			if (m == null)
				throw new NoSuchMethodException(target.getClass().getName() + "." + n + " (" + key + ")");
			methods.put(cacheKey, m);
		}
		try {
			return m.invoke(target, args);
		} catch (InvocationTargetException e) {
			Throwable t = e.getCause();
			if (t instanceof RuntimeException)
				throw (RuntimeException)t;
			if (t instanceof Error)
				throw (Error)t;
			throw e;
		}
	}

	private static Object field(Object target, Class<?> owner, String name) throws ReflectiveOperationException {
		Field f = owner.getDeclaredField(name);
		f.setAccessible(true);
		return f.get(target);
	}

	private Object kclass(Class<?> c) throws ReflectiveOperationException {
		return cls("kclass").getConstructor(Class.class).newInstance(c);
	}

	// ---- Waze's settings view model, as its settings screen gets it

	private void build() throws ReflectiveOperationException {
		if (viewModel != null)
			return;
		Context app = host.context();
		scope = scopeOf(map.optString("scopeId", "teslalinux-settings"), cls("scopeHost"));
		viewModel = call(scope, "scope.get", kclass(cls("viewModel")), null, null);
		/* Waze's settings screen loads its native settings data when it resumes */
		call(viewModel, "viewModel.load");
		registry = call(viewModel, "viewModel.registry");
		repository = call(viewModel, "viewModel.repository");
		lockService = call(viewModel, "viewModel.lockService");
		int theme = app.getResources().getIdentifier(map.optString("theme", "SettingActivity"), "style", app.getPackageName());
		themed = theme != 0 ? new ContextThemeWrapper(app, theme) : app;
		makeLifecycle();
		navigator = Proxy.newProxyInstance(cls("navigator").getClassLoader(), new Class<?>[] {cls("navigator")}, new InvocationHandler() {
			@Override
			public Object invoke(Object proxy, Method method, Object[] args) throws Throwable {
				return navigatorCall(method, args);
			}
		});
		Object root = root();
		if (root == null || !map.optString("root").equals(call(root, "node.id")))
			throw new IllegalStateException("the settings tree's root is not " + map.optString("root"));
		Log.i(TAG, "Waze's settings view model is built");
	}

	/*
	 * A container scope of Waze's dependency container, as Waze's screen of the kind SCOPE_HOST has
	 * one (its view models are defined in it; Waze's app-wide objects resolve from it too), made
	 * when there is none under ID
	 */
	private Object scopeOf(String id, Class<?> scopeHost) throws ReflectiveOperationException {
		Object koin = findMethod(cls("koinGlobal"), name("koinGlobal.get"), 0).invoke(null);
		Object s = call(koin, "koin.getScope", id);
		if (s != null)
			return s;
		Object qualifier = null;
		for (java.lang.reflect.Constructor<?> k : cls("typeQualifier").getConstructors())
			if (k.getParameterTypes().length == 1)
				qualifier = k.newInstance(kclass(scopeHost));
		if (qualifier == null)
			throw new NoSuchMethodException("type qualifier constructor");
		return call(koin, "koin.createScope", id, qualifier, null);
	}

	private final WazeVoice.Container container = new WazeVoice.Container() {
		@Override
		public Object get(String scopeId, Class<?> scopeHost, Class<?> type) throws ReflectiveOperationException {
			return call(scopeOf(scopeId, scopeHost), "scope.get", kclass(type), null, null);
		}

		@Override
		public void closeScope(String scopeId) {
			try {
				Object koin = findMethod(cls("koinGlobal"), name("koinGlobal.get"), 0).invoke(null);
				Object s = call(koin, "koin.getScope", scopeId);
				if (s != null)
					call(s, "scope.close");
			} catch (ReflectiveOperationException | RuntimeException e) {
				Log.w(TAG, "closing the container scope " + scopeId, e);
			}
		}
	};

	/* a lifecycle owner for the pages, resumed while the tree is served (Waze's pages observe on it) */
	private void makeLifecycle() throws ReflectiveOperationException {
		ClassLoader loader = cls("viewModel").getClassLoader();
		final Class<?> ownerIface = Class.forName("androidx.lifecycle.LifecycleOwner", false, loader);
		final Object[] reg = new Object[1];
		lifecycleOwner = Proxy.newProxyInstance(loader, new Class<?>[] {ownerIface}, new InvocationHandler() {
			@Override
			public Object invoke(Object proxy, Method method, Object[] args) {
				switch (method.getName()) {
					case "getLifecycle":
						return reg[0];
					case "hashCode":
						return System.identityHashCode(proxy);
					case "equals":
						return proxy == args[0];
					case "toString":
						return "teslalinux settings page";
					default:
						return null;
				}
			}
		});
		Class<?> registryClass = Class.forName("androidx.lifecycle.LifecycleRegistry", false, loader);
		reg[0] = registryClass.getConstructor(ownerIface).newInstance(lifecycleOwner);
		lifecycleRegistry = reg[0];
		setLifecycle("RESUMED");
	}

	@SuppressWarnings({"unchecked", "rawtypes"})
	private void setLifecycle(String state) throws ReflectiveOperationException {
		Class<?> stateClass = Class.forName("androidx.lifecycle.Lifecycle$State", false, cls("viewModel").getClassLoader());
		Object s = Enum.valueOf((Class<Enum>)stateClass, state);
		lifecycleRegistry.getClass().getMethod("setCurrentState", stateClass).invoke(lifecycleRegistry, s);
	}

	private Object root() throws ReflectiveOperationException {
		return call(registry, "registry.resolve", map.optString("root"));
	}

	private Object resolve(String path) throws ReflectiveOperationException {
		return call(registry, "registry.resolve", path);
	}

	/*
	 * The page a node is on, as Waze's settings page fragment is to it: the node it shows, its
	 * analytics name, the themed context, the lifecycle owner, the lock service, the settings
	 * repository and the navigator. Waze's interfaces for it are answered by return type (each of
	 * their methods returns a different kind of thing).
	 */
	private Object pageFor(final Object page) {
		Object p = pageProxies.get(page);
		if (p != null)
			return p;
		Class<?>[] ifaces = {cls("page"), cls("pageBase2"), cls("pageNav")};
		p = Proxy.newProxyInstance(cls("page").getClassLoader(), ifaces, new InvocationHandler() {
			@Override
			public Object invoke(Object proxy, Method method, Object[] args) throws Throwable {
				Class<?> r = method.getReturnType();
				String n = method.getName();
				if (n.equals("hashCode") && (args == null || args.length == 0))
					return System.identityHashCode(proxy);
				if (n.equals("equals") && args != null && args.length == 1)
					return proxy == args[0];
				if (n.equals("toString") && (args == null || args.length == 0))
					return "teslalinux settings page " + page;
				if (r == Context.class)
					return themed;
				if (r == String.class)
					return n.equals(name("page.analytic")) ? safeAnalytic(page) : null; /* else the origin: none */
				if (r.isInstance(page))
					return page;
				if (r.isInstance(lifecycleOwner))
					return lifecycleOwner;
				if (lockService != null && r.isInstance(lockService))
					return lockService;
				if (repository != null && r.isInstance(repository))
					return repository;
				if (r.isInstance(navigator))
					return navigator;
				if (r == boolean.class)
					return false;
				if (r == int.class)
					return 0;
				return null;
			}
		});
		pageProxies.put(page, p);
		return p;
	}

	private String safeAnalytic(Object node) {
		try {
			return (String)call(node, "node.analytic");
		} catch (ReflectiveOperationException | RuntimeException e) {
			return null;
		}
	}

	/* Waze's navigator: close the current page with a code (an edit page's save), or open a page */
	private Object navigatorCall(Method method, Object[] args) {
		if (method.getParameterTypes().length == 1 && method.getParameterTypes()[0] == int.class) {
			/* close with a code: the renderer closes its pages itself; an options page's close needs nothing */
			return null;
		}
		return null; /* the renderer opens pages itself; a flow of the current page: none */
	}

	// ---- the tree

	@Override
	public JSONObject tree() throws Exception {
		build();
		if (passes != null)
			passes.beginTree();
		if (recents != null)
			recents.beginTree();
		JSONObject root = node(root(), 0, null);
		if (root == null)
			throw new IllegalStateException("Waze shows no settings");
		return root;
	}

	private boolean is(Object o, String role) {
		Class<?> c = classes.get(role);
		return c != null && c.isInstance(o);
	}

	private String str(Object node, String key) throws ReflectiveOperationException {
		Object v = call(node, key);
		return v == null ? null : v.toString();
	}

	/* one node as the channel's NODE JSON, or null when Waze does not show it */
	private JSONObject node(Object node, int depth, Object page) throws ReflectiveOperationException, JSONException {
		if (node == null || depth > MAX_DEPTH)
			return null;
		if (!(Boolean)call(node, "node.visible"))
			return null;
		String type = ((Enum<?>)call(node, "node.type")).name();
		JSONObject j = new JSONObject();
		String path = str(node, "node.path");
		j.put("id", str(node, "node.id"));
		j.put("path", path);
		String title = str(node, "node.title");
		if (title != null)
			j.put("title", title);
		j.put("enabled", true);

		if (is(node, "ref")) {
			/* a reference: the node it refers to, under the reference's title and icon when it has them */
			String target = (String)field(node, cls("ref"), refTarget);
			Object t = resolve(target);
			if (t == null || !(Boolean)call(t, "node.visible"))
				return null;
			JSONObject tj;
			if (is(t, "container") && !is(t, "group") && !is(t, "choice")) {
				/* the row keeps its own path (the page it leads to is elsewhere in the tree, under its own) */
				tj = new JSONObject().put("type", "PAGE").put("link", str(t, "node.path")).put("id", str(node, "node.id")).put("path", path);
				String tt = str(t, "node.title");
				if (tt != null)
					tj.put("title", tt);
				putIcon(tj, t);
				putSummary(tj, t);
			} else {
				tj = node(t, depth + 1, page);
				if (tj == null)
					return null;
				/* under the reference's own path, so each row in the tree has one; changes sent
				 * to it go to the node it refers to */
				refTargets.put(path, target);
				tj.put("path", path).put("id", str(node, "node.id"));
			}
			tj.put("enabled", true);
			if (title != null)
				tj.put("title", title);
			Object icon = call(node, "node.icon");
			if (iconOf(icon) != 0)
				tj.put("icon", iconOf(icon));
			return tj;
		}

		putIcon(j, node);
		if (is(node, "report")) {
			/* a report's two switches (show on map, alert) on a page of their own */
			j.put("type", "PAGE").put("kind", "REPORT");
			putChildren(j, node, depth);
			putSummary(j, node);
			return j;
		}
		if (is(node, "container") && !is(node, "choice")) {
			boolean group = is(node, "group");
			j.put("type", group ? "GROUP" : "PAGE");
			if (is(node, "quickPage"))
				j.put("kind", "QUICK");
			putChildren(j, node, depth);
			if (!group)
				putSummary(j, node);
			JSONArray kids = j.optJSONArray("children");
			if (group && (kids == null || kids.length() == 0))
				return null;
			/* a page with nothing to set on it, only its explanation (the EV networks of a region
			 * Waze's server lists none for): Waze's row for it is off, so is this one */
			if (!group && kids != null && kids.length() > 0) {
				boolean onlyText = true;
				for (int i = 0; i < kids.length() && onlyText; i++) {
					String t = kids.getJSONObject(i).optString("type");
					onlyText = "FREE_TEXT".equals(t) || "SEPARATOR".equals(t);
				}
				if (onlyText)
					j.put("enabled", false);
			}
			return j;
		}
		putSubtitle(j, node);
		switch (type) {
			case "TOGGLE": {
				Object h = call(node, "toggle.handler");
				j.put("type", "TOGGLE").put("checked", (Boolean)call(h, "bool.get"));
				return j;
			}
			case "CHOICE": {
				j.put("type", "CHOICE");
				Object h = call(node, "choice.handler");
				String value = h != null ? (String)call(h, "value.get") : null;
				List<?> options = (List<?>)call(node, "container.children");
				if (options == null || options.size() <= 1) {
					/* options Waze loads only when its own row is made (the language list: one
					 * placeholder until the native side answers): that row made once, and the tree
					 * read again when the options have come */
					loadOptions(node, page, options);
					return null;
				}
				JSONArray a = new JSONArray();
				for (Object o : options) {
					if (!(Boolean)call(o, "node.visible"))
						continue;
					String oid = str(o, "node.id");
					JSONObject oj = new JSONObject().put("id", oid).put("title", str(o, "node.title")).put("enabled", true);
					String sub = str(o, "node.subtitle");
					if (sub != null)
						oj.put("subtitle", sub);
					int icon = iconOf(call(o, "node.icon"));
					if (icon != 0)
						oj.put("icon", icon);
					boolean selected = value != null ? value.equals(oid) : (Boolean)call(o, "option.selected");
					oj.put("selected", selected);
					a.put(oj);
				}
				j.put("options", a);
				return j;
			}
			case "CHOICE_OPTION": {
				/* an option outside a choice: one of a page's several picks (the EV connectors), which
				 * Waze's row switches on and off itself; a switch here, applied through that row */
				j.put("type", "TOGGLE").put("checked", (Boolean)call(node, "option.selected"));
				return j;
			}
			case "SELECTOR":
			case "CARD_SELECTOR": {
				j.put("type", type);
				/* a selector alone on a page of its own is untitled there: Waze's row shows the page's title */
				if (title == null && page != null && is(page, "container")) {
					String pt = str(page, "node.title");
					if (pt != null)
						j.put("title", pt);
				}
				Object h = call(node, "optionHolder.handler");
				String value = h != null ? (String)call(h, "value.get") : null;
				List<?> options = (List<?>)call(node, "optionHolder.options");
				JSONArray a = new JSONArray();
				String valueTitle = null;
				for (Object o : options) {
					String oid = str(o, "node.id");
					String ot = str(o, "node.title");
					JSONObject oj = new JSONObject().put("id", oid).put("enabled", true);
					if (ot != null)
						oj.put("title", ot);
					String sub = str(o, "node.subtitle");
					if (sub != null)
						oj.put("subtitle", sub);
					int icon = iconOf(call(o, "node.icon"));
					if (icon != 0)
						oj.put("icon", icon);
					boolean selected = oid != null && oid.equals(value);
					if (selected)
						valueTitle = ot;
					oj.put("selected", selected);
					a.put(oj);
				}
				j.put("options", a);
				if (valueTitle != null)
					j.put("value", valueTitle);
				return j;
			}
			case "SLIDER": {
				Object get = call(node, "slider.get");
				Object v = findMethod(get.getClass(), "invoke", 0).invoke(get);
				/* Waze's seek bar has no range of its own: Android's default, 0 to 100 */
				j.put("type", "SLIDER").put("value", ((Number)v).intValue()).put("min", 0).put("max", 100).put("step", 1);
				return j;
			}
			case "FREE_TEXT": {
				j.put("type", "FREE_TEXT");
				if (title != null)
					j.put("title", android.text.Html.fromHtml(title, 0).toString().trim());
				return j;
			}
			case "EDIT_TEXT": {
				Object h = call(node, "editText.handler");
				int kind = (Integer)call(node, "editText.kind");
				String text = h != null ? (String)call(h, "value.get") : "";
				j.put("type", "EDIT_TEXT");
				/* Waze's input kinds: 0 text, 1 email, 2 password, 3 a two-digit number, 4 read-only */
				String input = kind == 1 ? "email" : kind == 2 ? "password" : kind == 3 ? "number" : "text";
				j.put("input", input);
				if (kind == 4)
					j.put("enabled", false);
				j.put("text", kind == 2 ? "" : text == null ? "" : text);
				if (title != null)
					j.put("hint", title);
				if (kind == 3)
					j.put("maxLength", 2);
				return j;
			}
			case "SEPARATOR":
				return new JSONObject().put("type", "SEPARATOR").put("path", (page != null ? str(page, "node.path") : "") + "#separator" + System.identityHashCode(node));
			default:
				break;
		}
		/* Waze's "Current voice": its voice screen's list as a selector (WazeVoice) */
		if (voice != null && voice.rowId().equals(str(node, "node.id"))) {
			try {
				j.remove("subtitle"); /* the voice's name, now the selector's value */
				voice.fill(j);
				return j;
			} catch (ReflectiveOperationException | RuntimeException e) {
				Log.w(TAG, "Waze's voices", e);
				j.remove("options");
				j.remove("value");
				j.remove("loading");
			}
		}
		/* Waze's "Toll and HOV passes": its pass screen as a page of switches (WazePasses) */
		if (passes != null && passes.rowId().equals(str(node, "node.id"))) {
			try {
				passes.fill(j, path);
				return j;
			} catch (ReflectiveOperationException | RuntimeException e) {
				Log.w(TAG, "Waze's passes", e);
				j.remove("children");
				j.remove("subtitle");
			}
		}
		/* Waze's "Remove saved addresses": its row's action, with its confirmation (WazeClearEvents) */
		if (clearEvents != null && clearEvents.rowId().equals(str(node, "node.id"))) {
			clearEvents.fill(j);
			return j;
		}
		/* Waze's rows that open a web page or another app: sent with the page's address (WazeLinks) */
		if (links != null && links.has(path)) {
			try {
				links.fill(j, path);
				return j;
			} catch (ReflectiveOperationException | RuntimeException e) {
				Log.w(TAG, "the address of " + path, e);
				j.remove("url");
				j.remove("text");
				j.remove("pageTitle");
			}
		}
		/* Waze's "Recent locations": its history screen as a page of places (WazeRecents) */
		if (recents != null && recents.rowId().equals(str(node, "node.id"))) {
			try {
				recents.fill(j, path);
				return j;
			} catch (ReflectiveOperationException | RuntimeException e) {
				Log.w(TAG, "Waze's recent locations", e);
				j.remove("children");
				j.remove("loading");
			}
		}
		/* Waze's "Car icon": its car icon screen's list as a selector (WazeCars) */
		if (cars != null && cars.rowId().equals(str(node, "node.id"))) {
			String current = (String)j.remove("subtitle"); /* the car's name, now the selector's value */
			try {
				cars.fill(j, current);
				return j;
			} catch (ReflectiveOperationException | RuntimeException e) {
				Log.w(TAG, "Waze's car icons", e);
				j.remove("options");
				j.remove("value");
				j.remove("loading");
				j.remove("error");
				if (current != null)
					j.put("subtitle", current);
			}
		}
		j.put("type", "CUSTOM");
		j.put("kind", node.getClass().getSimpleName().isEmpty() ? type : type + ":" + node.getClass().getName());
		/* the account rows that start Waze's login (a guest's log in, a user's log out and switch):
		 * the car page runs that login (WazeLogin) */
		String flow = login != null ? login.rowFlow(str(node, "node.id")) : null;
		if (flow != null) {
			j.put("activatable", true).put("login", true).put("flow", flow);
			return j;
		}
		/* the rest are rows that open one of Waze's own screens (an activity, a fragment of its own, a
		 * dialog, the photo picker): the Car interface has no phone screens to show them on */
		j.put("activatable", false);
		j.put("phoneOnly", true);
		return j;
	}

	/* choices whose own row was made to load their options */
	private final IdentityHashMap<Object, Boolean> loading = new IdentityHashMap<>();
	private boolean closed;
	/* the paths of reference rows sent as the node they refer to, and that node's path */
	private final java.util.HashMap<String, String> refTargets = new java.util.HashMap<>();
	private final android.os.Handler main = new android.os.Handler(android.os.Looper.getMainLooper());
	private static final long OPTIONS_POLL_MS = 200, OPTIONS_WAIT_MS = 10_000;

	private void loadOptions(final Object choice, Object page, final List<?> before) {
		if (loading.containsKey(choice))
			return;
		loading.put(choice, Boolean.TRUE);
		try {
			call(choice, "node.view", pageFor(page));
		} catch (ReflectiveOperationException | RuntimeException e) {
			Log.w(TAG, "the options of " + safePath(choice), e);
			return;
		}
		final Object first = before == null || before.isEmpty() ? null : before.get(0);
		final long until = android.os.SystemClock.uptimeMillis() + OPTIONS_WAIT_MS;
		main.postDelayed(new Runnable() {
			@Override
			public void run() {
				if (closed)
					return;
				try {
					List<?> now = (List<?>)call(choice, "container.children");
					if (now != null && (now.size() > 1 || (now.size() == 1 && now.get(0) != first))) {
						host.changed();
						return;
					}
				} catch (ReflectiveOperationException | RuntimeException e) {
					Log.w(TAG, "the options of " + safePath(choice), e);
					return;
				}
				if (android.os.SystemClock.uptimeMillis() < until)
					main.postDelayed(this, OPTIONS_POLL_MS);
			}
		}, OPTIONS_POLL_MS);
	}

	private void putChildren(JSONObject j, Object container, int depth) throws ReflectiveOperationException, JSONException {
		if (!opened.containsKey(container)) {
			opened.put(container, Boolean.TRUE);
			try {
				call(container, "container.open", pageFor(container));
			} catch (RuntimeException e) {
				Log.w(TAG, "the open hook of " + safePath(container), e);
			}
		}
		List<?> kids = (List<?>)call(container, "container.children");
		JSONArray a = new JSONArray();
		if (kids != null)
			for (Object k : kids) {
				JSONObject kj;
				try {
					kj = node(k, depth + 1, container);
				} catch (RuntimeException e) {
					/* one node Waze cannot report here leaves the rest of its page */
					Log.w(TAG, "setting " + safePath(k), e);
					continue;
				}
				if (kj != null)
					a.put(kj);
			}
		j.put("children", dividers(a));
	}

	/*
	 * Waze's dividers between the rows it shows: one where two or more stand together (the rows between
	 * them hidden), none at a page's start or end, and none beside a group, which has its header
	 */
	private static JSONArray dividers(JSONArray in) throws JSONException {
		JSONArray out = new JSONArray();
		for (int i = 0; i < in.length(); i++) {
			JSONObject n = in.getJSONObject(i);
			if ("SEPARATOR".equals(n.optString("type"))) {
				JSONObject prev = out.length() > 0 ? out.getJSONObject(out.length() - 1) : null;
				JSONObject next = null;
				for (int k = i + 1; k < in.length() && next == null; k++)
					if (!"SEPARATOR".equals(in.getJSONObject(k).optString("type")))
						next = in.getJSONObject(k);
				if (prev == null || next == null || "SEPARATOR".equals(prev.optString("type"))
				    || "GROUP".equals(prev.optString("type")) || "GROUP".equals(next.optString("type")))
					continue;
			}
			out.put(n);
		}
		return out;
	}

	private String safePath(Object node) {
		try {
			return str(node, "node.path");
		} catch (ReflectiveOperationException | RuntimeException e) {
			return String.valueOf(node);
		}
	}

	private void putSubtitle(JSONObject j, Object node) throws ReflectiveOperationException, JSONException {
		String sub = str(node, "node.subtitle");
		if (sub != null && !sub.isEmpty())
			j.put("subtitle", sub);
	}

	/* a page row's summary: the selected option or the switch of the child Waze summarises, else its subtitle */
	private void putSummary(JSONObject j, Object page) throws ReflectiveOperationException, JSONException {
		String sub = null;
		if (is(page, "pageBase")) {
			try {
				sub = str(page, "pageBase.summary");
			} catch (RuntimeException e) {
				sub = null;
			}
		}
		if (sub == null)
			sub = str(page, "node.subtitle");
		if (sub != null && !sub.isEmpty())
			j.put("subtitle", sub);
	}

	private void putIcon(JSONObject j, Object node) throws ReflectiveOperationException, JSONException {
		int icon = iconOf(call(node, "node.icon"));
		if (icon != 0)
			j.put("icon", icon);
	}

	/* an icon source as a channel icon id: a drawable resource (the night one in night mode) or a drawable */
	private int iconOf(Object source) throws ReflectiveOperationException {
		if (source == null)
			return 0;
		if (is(source, "iconRes")) {
			return iconOfRes((Integer)call(source, "iconRes.id"));
		}
		if (is(source, "iconImage")) {
			Drawable d = (Drawable)call(source, "iconImage.drawable");
			return d == null ? 0 : host.icon(d, null, ICON_PX);
		}
		return 0;
	}

	/* a drawable resource of Waze's as a channel icon id (its night drawable in night mode) */
	private int iconOfRes(int res) {
		if (res == 0)
			return 0;
		boolean night = host.night();
		Context ctx = night ? nightContext() : themed;
		Drawable d;
		try {
			d = ctx.getDrawable(res);
		} catch (RuntimeException e) {
			return 0;
		}
		String key;
		try {
			key = ctx.getResources().getResourceEntryName(res);
		} catch (Resources.NotFoundException e) {
			key = "res" + res;
		}
		return host.icon(d, key + (night ? ":night" : ""), ICON_PX);
	}

	private Context nightContext;

	private Context nightContext() {
		if (nightContext == null) {
			Configuration c = new Configuration(themed.getResources().getConfiguration());
			c.uiMode = (c.uiMode & ~Configuration.UI_MODE_NIGHT_MASK) | Configuration.UI_MODE_NIGHT_YES;
			nightContext = themed.createConfigurationContext(c);
		}
		return nightContext;
	}

	// ---- changes

	@Override
	public void apply(String path, JSONObject change) throws Exception {
		build();
		if (passes != null && passes.owns(path)) {
			if (!change.has("checked"))
				throw new Refused("Not a switch");
			passes.apply(path, change.getBoolean("checked"));
			return;
		}
		if (recents != null && recents.owns(path)) {
			if (!change.has("action"))
				throw new Refused("Not an action");
			recents.action(path, change.getString("action"));
			return;
		}
		String target = refTargets.get(path);
		Object node = resolve(target != null ? target : path);
		if (node == null || !(Boolean)call(node, "node.visible"))
			throw new Refused("This setting is not there any more");
		if (voice != null && change.has("option") && voice.rowId().equals(str(node, "node.id"))) {
			voice.select(change.getString("option"));
			return;
		}
		if (cars != null && change.has("option") && cars.rowId().equals(str(node, "node.id"))) {
			cars.select(change.getString("option"));
			return;
		}
		if (clearEvents != null && change.optBoolean("activate") && clearEvents.rowId().equals(str(node, "node.id"))) {
			clearEvents.activate();
			return;
		}
		View row = newRow();
		Object page = call(node, "node.parent");
		if (change.has("checked") && is(node, "option") && !is(page, "choice")) {
			/* one of a page's several picks: Waze's own row for it, clicked, as on its phone screen */
			boolean z = change.getBoolean("checked");
			if ((Boolean)call(node, "option.selected") == z)
				return;
			View own = (View)call(node, "node.view", pageFor(page));
			if (own == null || !own.performClick())
				throw new Refused("Waze changes this only on its phone screen");
			return;
		}
		if (change.has("checked")) {
			if (!is(node, "toggle"))
				throw new Refused("Not a switch");
			boolean z = change.getBoolean("checked");
			Object h = call(node, "toggle.handler");
			/* as Waze's switch row: the handler may veto (it shows its own confirmation then) */
			if (!(Boolean)call(h, "bool.gate", row, z))
				throw new Refused("Waze asks to confirm this change on its phone screen");
			call(h, "bool.set", row, z);
			return;
		}
		if (change.has("option")) {
			String id = change.getString("option");
			if (is(node, "choice")) {
				Object option = null;
				for (Object o : (List<?>)call(node, "container.children"))
					if (id.equals(str(o, "node.id")))
						option = o;
				if (option == null)
					throw new Refused("That choice is not there any more");
				/* as Waze's options page: the choice node is the page the option row is on */
				call(node, "choice.select", option, pageFor(node));
				return;
			}
			if (is(node, "optionHolder")) {
				Object h = call(node, "optionHolder.handler");
				String old = (String)call(h, "value.get");
				boolean found = false;
				for (Object o : (List<?>)call(node, "optionHolder.options"))
					found |= id.equals(str(o, "node.id"));
				if (!found)
					throw new Refused("That choice is not there any more");
				call(h, "value.set", row, id, old);
				return;
			}
			throw new Refused("Not a choice");
		}
		if (change.has("value")) {
			if (!is(node, "slider"))
				throw new Refused("Not a slider");
			Object set = call(node, "slider.set");
			findMethod(set.getClass(), "invoke", 1).invoke(set, Integer.valueOf(change.getInt("value")));
			return;
		}
		if (change.has("text")) {
			if (!is(node, "editText"))
				throw new Refused("Not a text field");
			Object h = call(node, "editText.handler");
			String old = (String)call(h, "value.get");
			call(h, "value.set", row, change.getString("text"), old);
			commitPage(page);
			return;
		}
		throw new Refused("Waze changes this only on its phone screen");
	}

	/* a row view as Waze's handlers get it (some read or cast it) */
	private View newRow() throws ReflectiveOperationException {
		return (View)cls("settingsView").getConstructor(Context.class).newInstance(themed);
	}

	/*
	 * An edit page's save, as when Waze's page closes with its Save: the page's close handler
	 * saves what its fields buffered, then the repository's close with the same code.
	 */
	private void commitPage(Object page) throws ReflectiveOperationException {
		int code = pageSaveCode;
		for (Object p = page; p != null; p = call(p, "node.parent")) {
			if (!is(p, "container"))
				continue;
			Object handler = field(p, cls("container"), closeHandlerField);
			if (handler != null) {
				Method close = findMethod(handler.getClass(), name("closeHandler.close"), 2);
				if (close != null)
					close.invoke(handler, p, code);
				break;
			}
		}
		Method commit = findMethod(repository.getClass(), name("repository.commit"), 1);
		if (commit != null) {
			Class<?> t = commit.getParameterTypes()[0];
			commit.invoke(repository, t == int.class ? (Object)code : Integer.valueOf(code));
		}
	}

	@Override
	public void close() {
		closed = true;
		main.removeCallbacksAndMessages(null);
		try {
			if (lifecycleRegistry != null)
				setLifecycle("DESTROYED");
			if (viewModel != null) {
				Method cleared = findMethod(viewModel.getClass(), "onCleared", 0);
				if (cleared != null)
					cleared.invoke(viewModel);
			}
			if (scope != null)
				call(scope, "scope.close");
		} catch (ReflectiveOperationException | RuntimeException e) {
			Log.w(TAG, "releasing Waze's settings view model", e);
		}
		viewModel = null;
		scope = null;
		registry = null;
		opened.clear();
		pageProxies.clear();
		if (login != null)
			login.close();
		if (voice != null)
			voice.close();
		if (passes != null)
			passes.close();
		if (cars != null)
			cars.close();
		if (recents != null)
			recents.close();
	}

	// ---- Waze's login

	@Override
	public boolean login(JSONObject op) throws Exception {
		return login != null && login.op(op);
	}

	@Override
	public JSONObject loginState() {
		return login == null ? null : login.state();
	}
}
