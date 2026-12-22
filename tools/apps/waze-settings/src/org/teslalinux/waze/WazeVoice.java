package org.teslalinux.waze;

import android.atl.carhost.ATLAppSettingsProvider;
import android.content.Context;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.util.Log;
import java.lang.reflect.Field;
import java.lang.reflect.InvocationTargetException;
import java.lang.reflect.Method;
import java.util.HashMap;
import java.util.List;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

/**
 * teslalinux: Waze's navigation voice, chosen on the car page (the settings row "Current voice").
 *
 * <p>On its phone, Waze's row opens a voice screen of its own whose view model loads the voices
 * from Waze's server (with the names of their languages) and the voices the driver recorded, and
 * selects one by downloading its files and making it Waze's voice. This class gets that view model
 * from Waze's dependency container as the voice screen does, loads the list the same way, sends the
 * row as a selector of those voices, and selects as the screen does when a voice is tapped. What is
 * selected comes from Waze's voice repository (the voice Waze speaks with), not from the screen's
 * answer, which shows a voice as selected before its download finished: after a selection the
 * repository is watched until the voice is Waze's, and the tree is read again then (or when the
 * download gave up: the row then shows the voice Waze still has).
 *
 * <p>Recording, sharing and previewing voices need Waze's phone screens and are not offered; a
 * recorded voice that is not on this device yet is not listed. Main thread only, as Waze's screen.
 */
final class WazeVoice {
	private static final String TAG = "WazeVoice";
	private static final long POLL_MS = 300;
	/** a selection downloads the voice's files: how long it may take before the row shows what Waze has */
	private static final long SELECT_WAIT_MS = 60_000;
	/** how long the list may take to load */
	private static final long LOAD_WAIT_MS = 30_000;

	/** the adapter's access to Waze's dependency container */
	interface Container {
		/** an instance of TYPE from the container scope SCOPE_ID of the kind of SCOPE_HOST (made when missing) */
		Object get(String scopeId, Class<?> scopeHost, Class<?> type) throws ReflectiveOperationException;

		void closeScope(String scopeId);
	}

	private final JSONObject map;
	private final ClassLoader loader;
	private final Context context;
	private final Container container;
	private final Runnable changed;
	private final Handler main = new Handler(Looper.getMainLooper());
	private final HashMap<String, Class<?>> classes = new HashMap<>();
	private JSONObject methods, fields, strings;

	private Object viewModel, repository, names;
	private boolean loadStarted, closed;
	private long loadUntil;
	private String pendingId;	/* a voice selected and not yet Waze's */
	private long pendingUntil;
	private boolean watching;

	WazeVoice(JSONObject map, ClassLoader loader, Context context, Container container, Runnable changed) {
		this.map = map;
		this.loader = loader;
		this.context = context;
		this.container = container;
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
			fields = map.getJSONObject("fields");
			for (java.util.Iterator<String> it = methods.keys(); it.hasNext();) {
				String k = it.next();
				Class<?> owner = classes.get(k.substring(0, k.indexOf('.')));
				if (owner != null && findMethod(owner, methods.getString(k), -1) == null)
					throw new NoSuchMethodException(owner.getName() + "." + methods.getString(k) + " (" + k + ")");
			}
			classes.get("allVoices").getDeclaredField(fields.getString("allVoices.error"));
			strings = map.getJSONObject("strings");
			for (java.util.Iterator<String> it = strings.keys(); it.hasNext();) {
				String k = it.next();
				if (stringId(strings.getString(k)) == 0)
					throw new NoSuchFieldException("string " + strings.getString(k));
			}
			return true;
		} catch (JSONException | ReflectiveOperationException | LinkageError e) {
			Log.w(TAG, "the voice names do not fit the installed Waze", e);
			return false;
		}
	}

	String rowId() {
		return map.optString("row");
	}

	/*
	 * The row as a selector: Waze's voices (the driver's recorded ones first, as on Waze's screen),
	 * the one Waze speaks with selected, its name as the row's value. While the list loads, or when
	 * Waze's server could not be reached, only the current voice.
	 */
	void fill(JSONObject j) throws ReflectiveOperationException, JSONException {
		ensure();
		String currentId = currentId();
		String currentName = (String)call(names, "names.current", false);
		j.put("type", "SELECTOR");
		if (currentName != null)
			j.put("value", currentName);
		JSONArray options = new JSONArray();
		Object state = state();
		boolean loaded = state != null && is(state, "allVoices") && !(Boolean)call(state, "allVoices.loading")
		                 && !((List<?>)call(state, "allVoices.voices")).isEmpty();
		if (loaded) {
			for (Object o : (List<?>)call(state, "allVoices.recorded"))
				if (map.optString("recordedReady").equals(name(call(o, "recordedOption.state"))))
					options.put(option(o, currentId));
			for (Object o : (List<?>)call(state, "allVoices.voices"))
				options.put(option(o, currentId));
		} else {
			if (currentId != null && currentName != null)
				options.put(new JSONObject().put("id", currentId).put("title", currentName).put("enabled", true).put("selected", true));
			boolean failed = state != null && errorOf(state) != null;
			if (!failed && SystemClock.uptimeMillis() < loadUntil)
				j.put("loading", true);
		}
		if (pendingId != null)
			j.put("loading", true);
		j.put("options", options);
	}

	/*
	 * An option with the line under its name that Waze's screen shows: "Recorded by you" or "Shared
	 * with you" under a recorded voice, "Including street names" under a voice Waze speaks with
	 * text-to-speech (whose description from the server is a key, not words), the server's
	 * description under any other voice.
	 */
	private JSONObject option(Object o, String currentId) throws ReflectiveOperationException, JSONException {
		String id = (String)call(o, "option.id");
		JSONObject oj = new JSONObject().put("id", id).put("enabled", true);
		String title = (String)call(o, "option.name");
		if (title != null)
			oj.put("title", title);
		String sub;
		if (is(o, "recordedOption"))
			sub = text((Boolean)call(o, "recordedOption.mine") ? "recordedMine" : "recordedShared");
		else if (is(o, "streetNamesOption"))
			sub = text("streetNames");
		else
			sub = (String)call(o, "option.description");
		if (sub != null && !sub.trim().isEmpty())
			oj.put("subtitle", sub.trim());
		oj.put("selected", id != null && id.equals(currentId));
		return oj;
	}

	/* as a tap on a voice of Waze's screen */
	void select(String id) throws ReflectiveOperationException, ATLAppSettingsProvider.Refused {
		ensure();
		Object state = state();
		if (state == null || !is(state, "allVoices"))
			throw new ATLAppSettingsProvider.Refused("Waze's voices are still loading");
		if (id.equals(currentId()))
			return;
		Object event = null;
		for (Object o : (List<?>)call(state, "allVoices.recorded"))
			if (id.equals(call(o, "option.id"))) {
				if (!map.optString("recordedReady").equals(name(call(o, "recordedOption.state"))))
					throw new ATLAppSettingsProvider.Refused("This recorded voice is not on this device yet");
				event = newInstance("selectRecorded", o);
			}
		if (event == null)
			for (Object o : (List<?>)call(state, "allVoices.voices"))
				if (id.equals(call(o, "option.id")))
					event = newInstance("selectVoice", o);
		if (event == null)
			throw new ATLAppSettingsProvider.Refused("This voice is not in Waze's list any more");
		call(viewModel, "viewModel.send", event);
		Log.i(TAG, "voice selected; Waze downloads it");
		pendingId = id;
		pendingUntil = SystemClock.uptimeMillis() + SELECT_WAIT_MS;
		watch();
	}

	void close() {
		closed = true;
		main.removeCallbacks(watchTask);
		if (viewModel != null) {
			/* the screen's view model cleared as when Waze's screen goes: its collectors stop
			 * (a selection in progress goes on: Waze runs it in a scope of its own) */
			try {
				Method clear = null;
				for (Class<?> k = viewModel.getClass(); k != null && clear == null; k = k.getSuperclass())
					for (Method m : k.getDeclaredMethods())
						if (m.getParameterTypes().length == 0 && m.getName().startsWith("clear"))
							clear = m;
				if (clear != null) {
					clear.setAccessible(true);
					clear.invoke(viewModel);
				}
			} catch (ReflectiveOperationException | RuntimeException e) {
				Log.w(TAG, "clearing Waze's voice view model", e);
			}
		}
		container.closeScope(map.optString("scopeId"));
		viewModel = null;
	}

	// ---- inside

	private void ensure() throws ReflectiveOperationException {
		if (viewModel == null) {
			String id = map.optString("scopeId");
			Class<?> screen = classes.get("screen");
			viewModel = container.get(id, screen, classes.get("viewModel"));
			repository = container.get(id, screen, classes.get("repository"));
			names = container.get(id, screen, classes.get("names"));
		}
		if (!loadStarted) {
			loadStarted = true;
			loadUntil = SystemClock.uptimeMillis() + LOAD_WAIT_MS;
			call(viewModel, "viewModel.load");
			watch();
		}
	}

	private Object state() throws ReflectiveOperationException {
		Object flow = call(viewModel, "viewModel.state");
		return flow == null ? null : call(flow, "stateFlow.value");
	}

	private Object errorOf(Object state) throws ReflectiveOperationException {
		Field f = classes.get("allVoices").getDeclaredField(fields.optString("allVoices.error"));
		f.setAccessible(true);
		return f.get(state);
	}

	/* the voice Waze speaks with: a recorded voice's id when one is on, else the voice's */
	private String currentId() throws ReflectiveOperationException {
		Object cur = call(repository, "repository.current");
		if (cur == null)
			return null;
		String recorded = (String)call(cur, "current.recorded");
		if (recorded != null)
			return recorded;
		Object asset = call(cur, "current.asset");
		return asset == null ? null : (String)call(asset, "asset.id");
	}

	private void watch() {
		if (watching || closed)
			return;
		watching = true;
		main.postDelayed(watchTask, POLL_MS);
	}

	private boolean listReported;

	private final Runnable watchTask = new Runnable() {
		@Override
		public void run() {
			watching = false;
			if (closed)
				return;
			boolean again = false;
			try {
				long now = SystemClock.uptimeMillis();
				Object state = state();
				boolean loading = state == null || (Boolean)call(state, "allVoices.loading")
				                  || (((List<?>)call(state, "allVoices.voices")).isEmpty() && errorOf(state) == null);
				if (!listReported) {
					if (!loading || now > loadUntil) {
						listReported = true;
						if (state != null && errorOf(state) != null)
							Log.w(TAG, "Waze could not load its voices (no connection to its server?)");
						changed.run();
					} else {
						again = true;
					}
				}
				if (pendingId != null) {
					if (pendingId.equals(currentId())) {
						Log.i(TAG, "the selected voice is Waze's now");
						pendingId = null;
						changed.run();
					} else if (now > pendingUntil) {
						Log.w(TAG, "the selected voice did not become Waze's (its download failed?)");
						pendingId = null;
						changed.run();
					} else {
						again = true;
					}
				}
			} catch (ReflectiveOperationException | RuntimeException e) {
				Log.w(TAG, "watching Waze's voices", e);
			}
			if (again)
				watch();
		}
	};

	private int stringId(String name) {
		return context.getResources().getIdentifier(name, "string", context.getPackageName());
	}

	/* a string of the map by its key, in Waze's language (Waze's own string provider, as its screen) */
	private String text(String key) {
		int id = stringId(strings.optString(key));
		if (id == 0)
			return null;
		try {
			Method get = findMethod(classes.get("strings"), methods.optString("strings.get"), 0);
			Object provider = get.invoke(null);
			Method m = findMethod(provider.getClass(), methods.optString("text.get"), 2);
			return (String)m.invoke(provider, id, new Object[0]);
		} catch (ReflectiveOperationException | RuntimeException e) {
			return context.getString(id);
		}
	}

	private boolean is(Object o, String role) {
		Class<?> c = classes.get(role);
		return c != null && c.isInstance(o);
	}

	private static String name(Object e) {
		return e instanceof Enum ? ((Enum<?>)e).name() : null;
	}

	private Object newInstance(String role, Object arg) throws ReflectiveOperationException {
		for (java.lang.reflect.Constructor<?> k : classes.get(role).getDeclaredConstructors())
			if (k.getParameterTypes().length == 1 && k.getParameterTypes()[0].isInstance(arg)) {
				k.setAccessible(true);
				return k.newInstance(arg);
			}
		throw new NoSuchMethodException(classes.get(role).getName() + "(" + arg.getClass().getName() + ")");
	}

	private Object call(Object target, String key, Object... args) throws ReflectiveOperationException {
		Method m = findMethod(target.getClass(), methods.optString(key), args.length);
		if (m == null)
			throw new NoSuchMethodException(target.getClass().getName() + "." + methods.optString(key) + " (" + key + ")");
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
