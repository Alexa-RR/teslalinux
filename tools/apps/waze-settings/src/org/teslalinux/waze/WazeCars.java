package org.teslalinux.waze;

import android.atl.carhost.ATLAppSettingsProvider;
import android.content.Context;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.drawable.BitmapDrawable;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.util.Log;
import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.lang.reflect.InvocationTargetException;
import java.lang.reflect.Method;
import java.net.HttpURLConnection;
import java.net.URL;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

/**
 * teslalinux: the car icon Waze draws for the driver on its map, chosen on the car page (the
 * settings row "Car icon").
 *
 * <p>On its phone the row opens a screen of Waze's own whose view model loads the car icons from
 * Waze's server (a name and a picture each, the selected one checked) and, when one is tapped,
 * downloads it and makes it the driver's car. This class gets that view model from Waze's dependency
 * container as the screen does, sends the row as a selector of those cars with their pictures, and
 * selects as the screen does. What is selected comes from the view model, which follows Waze's car
 * repository: after a selection the row shows the new car once Waze has it, or Waze's message when
 * it could not be saved.
 *
 * <p>The view model's work (the list's request, a car's download) runs in a scope of its own that
 * clearing the view model cancels, as on Waze's screen when it closes: a car being downloaded when
 * the tree closes is waited for first. Main thread only, as Waze's screen; the pictures are fetched
 * on a thread of their own, as Waze's image loader does.
 */
final class WazeCars {
	private static final String TAG = "WazeCars";
	private static final long POLL_MS = 300;
	/** how long a selection may take (the car's files are downloaded) before the row shows what Waze has */
	private static final long SELECT_WAIT_MS = 60_000;
	/** how long the list may take to load */
	private static final long LOAD_WAIT_MS = 30_000;
	/** after the list could not be loaded, how long before a reading of the tree asks Waze's server again */
	private static final long RETRY_AFTER_MS = 30_000;
	/** the pictures: Waze draws them in a 40dp circle; sent as the tree's other icons are */
	private static final int PICTURE_PX = 60;
	/** pictures coming one after another: the tree is read again once, this long after the latest */
	private static final long PICTURES_BATCH_MS = 1000;

	/* the pictures fetched, by address, for the life of the process (Waze's own image cache is in-memory too) */
	private static final HashMap<String, Bitmap> pictures = new HashMap<>();
	private static final HashSet<String> fetching = new HashSet<>();
	private static final ExecutorService fetcher = Executors.newSingleThreadExecutor();

	/** the adapter's icons: a channel icon id for a picture */
	interface Icons {
		int icon(BitmapDrawable picture, String key, int px);
	}

	private final JSONObject map;
	private final ClassLoader loader;
	private final Context context;
	private final WazeVoice.Container container;
	private final Icons icons;
	private final Runnable changed;
	private final Handler main = new Handler(Looper.getMainLooper());
	private final HashMap<String, Class<?>> classes = new HashMap<>();
	private JSONObject methods, strings;

	private Object viewModel;
	private long loadUntil, retryAt;
	private String pendingId;	/* a car selected and not yet Waze's */
	private long pendingUntil;
	private String error;		/* Waze's message, sent once in the next reading of the tree */
	private boolean listReported, watching, closed;

	WazeCars(JSONObject map, ClassLoader loader, Context context, WazeVoice.Container container, Icons icons, Runnable changed) {
		this.map = map;
		this.loader = loader;
		this.context = context;
		this.container = container;
		this.icons = icons;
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
					continue; /* found on the object at run time (a flow's value, the string provider's text) */
				if (findMethod(owner, methods.getString(k), -1) == null)
					throw new NoSuchMethodException(owner.getName() + "." + methods.getString(k) + " (" + k + ")");
			}
			for (java.util.Iterator<String> it = strings.keys(); it.hasNext();) {
				String k = it.next();
				if (stringId(strings.getString(k)) == 0)
					throw new NoSuchFieldException("string " + strings.getString(k));
			}
			return true;
		} catch (JSONException | ReflectiveOperationException | LinkageError e) {
			Log.w(TAG, "the car icon names do not fit the installed Waze", e);
			return false;
		}
	}

	String rowId() {
		return map.optString("row");
	}

	/*
	 * The row as a selector of Waze's cars, each with its picture and Waze's name for it, the
	 * driver's car selected and its name the row's value. While the list loads, or when Waze's
	 * server could not be reached, only the driver's car (Waze's row names it: CURRENT).
	 */
	void fill(JSONObject j, String current) throws ReflectiveOperationException, JSONException {
		ensure();
		j.put("type", "SELECTOR");
		if (current != null)
			j.put("value", current);
		JSONArray options = new JSONArray();
		Object state = state();
		List<?> cars = state == null ? null : (List<?>)call(state, "state.cars");
		if (cars != null && !cars.isEmpty()) {
			for (Object car : cars) {
				String id = (String)call(car, "car.id");
				String name = carName((String)call(car, "car.name"));
				boolean selected = (Boolean)call(car, "car.selected");
				JSONObject o = new JSONObject().put("id", id).put("title", name).put("enabled", true).put("selected", selected);
				int icon = picture((String)call(car, "car.picture"), id);
				if (icon != 0)
					o.put("icon", icon);
				if (selected && pendingId == null)
					j.put("value", name);
				options.put(o);
			}
		} else {
			if (current != null)
				options.put(new JSONObject().put("id", "").put("title", current).put("enabled", true).put("selected", true));
			if (state != null && (Boolean)call(state, "state.loading") && SystemClock.uptimeMillis() < loadUntil)
				j.put("loading", true);
		}
		if (pendingId != null)
			j.put("loading", true);
		if (error != null) {
			j.put("error", error);
			error = null;
		}
		j.put("options", options);
	}

	/* as a tap on a car of Waze's screen */
	void select(String id) throws ReflectiveOperationException, ATLAppSettingsProvider.Refused {
		ensure();
		Object state = state();
		List<?> cars = state == null ? null : (List<?>)call(state, "state.cars");
		if (cars == null || cars.isEmpty())
			throw new ATLAppSettingsProvider.Refused(text("loadFailed"));
		Object car = null;
		for (Object c : cars)
			if (id.equals(call(c, "car.id")))
				car = c;
		if (car == null)
			throw new ATLAppSettingsProvider.Refused("This car icon is not in Waze's list any more");
		if ((Boolean)call(car, "car.selected"))
			return;
		call(viewModel, "viewModel.select", id);
		Log.i(TAG, "car icon selected; Waze downloads it");
		pendingId = id;
		pendingUntil = SystemClock.uptimeMillis() + SELECT_WAIT_MS;
		watch();
	}

	void close() {
		closed = true;
		if (pendingId != null && SystemClock.uptimeMillis() < pendingUntil) {
			/* a car still downloading: clearing the view model now would cancel it (Waze's screen
			 * stays until the car is applied); released once the selection is over */
			watch();
			return;
		}
		release();
	}

	// ---- inside

	private void ensure() throws ReflectiveOperationException {
		if (viewModel != null)
			return;
		long now = SystemClock.uptimeMillis();
		if (now < retryAt)
			return;
		/* as Waze's screen: its view model, which asks Waze's server for the cars when it is made */
		viewModel = container.get(map.optString("scopeId"), classes.get("screen"), classes.get("viewModel"));
		loadUntil = now + LOAD_WAIT_MS;
		listReported = false;
		watch();
	}

	private Object state() throws ReflectiveOperationException {
		if (viewModel == null)
			return null;
		Object flow = call(viewModel, "viewModel.state");
		return flow == null ? null : call(flow, "stateFlow.value");
	}

	private String errorKind(Object state) throws ReflectiveOperationException {
		Object e = call(state, "state.error");
		if (e == null)
			return null;
		if (classes.get("loadFailed").isInstance(e))
			return "loadFailed";
		/* Waze has the two: the list's failure and a selection's */
		return "selectFailed";
	}

	private void watch() {
		if (watching)
			return;
		watching = true;
		main.postDelayed(watchTask, POLL_MS);
	}

	private final Runnable watchTask = new Runnable() {
		@Override
		public void run() {
			watching = false;
			boolean again = false;
			try {
				long now = SystemClock.uptimeMillis();
				Object state = state();
				if (state == null)
					return;
				String kind = errorKind(state);
				boolean loading = (Boolean)call(state, "state.loading");
				List<?> cars = (List<?>)call(state, "state.cars");
				if (!listReported) {
					if ("loadFailed".equals(kind) || (!loading && !cars.isEmpty()) || now > loadUntil) {
						listReported = true;
						if ("loadFailed".equals(kind) || cars.isEmpty()) {
							/* as Waze's screen, which says so and closes: this view model is done;
							 * a later reading of the tree asks again */
							Log.w(TAG, "Waze could not load its car icons (no connection to its server?)");
							error = text("loadFailed");
							retryAt = now + RETRY_AFTER_MS;
							release();
						}
						if (!closed)
							changed.run();
					} else {
						again = true;
					}
				}
				if (pendingId != null && viewModel != null) {
					String selected = null;
					for (Object c : cars)
						if ((Boolean)call(c, "car.selected"))
							selected = (String)call(c, "car.id");
					if ("selectFailed".equals(kind)) {
						Log.w(TAG, "Waze could not save the car icon");
						/* Waze's dialog, dismissed as there once it was shown */
						error = text("selectFailed");
						call(viewModel, "viewModel.dismissError");
						pendingId = null;
						if (!closed)
							changed.run();
					} else if (pendingId.equals(selected) && !loading) {
						Log.i(TAG, "the selected car icon is Waze's now");
						pendingId = null;
						if (!closed)
							changed.run();
					} else if (now > pendingUntil) {
						Log.w(TAG, "the selected car icon did not become Waze's");
						pendingId = null;
						if (!closed)
							changed.run();
					} else {
						again = true;
					}
					if (pendingId == null && closed)
						release();
				}
			} catch (ReflectiveOperationException | RuntimeException e) {
				Log.w(TAG, "watching Waze's car icons", e);
			}
			if (again)
				watch();
		}
	};

	/* the view model cleared as when Waze's screen goes (its scope's work cancelled), and its container scope closed */
	private void release() {
		main.removeCallbacks(watchTask);
		main.removeCallbacks(picturesCame);
		watching = false;
		if (viewModel != null) {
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
				Log.w(TAG, "clearing Waze's car icon view model", e);
			}
		}
		container.closeScope(map.optString("scopeId"));
		viewModel = null;
	}

	/* a car's name: Waze's text for its name key (as its screen shows it), else the key */
	private String carName(String key) {
		if (key == null)
			return null;
		try {
			Object provider = callStatic("strings", "strings.get");
			Method m = findMethod(provider.getClass(), methods.optString("text.byKey"), 1);
			String s = m == null ? null : (String)m.invoke(provider, key);
			return s == null || s.isEmpty() ? key : s;
		} catch (ReflectiveOperationException | RuntimeException e) {
			return key;
		}
	}

	/*
	 * A car's picture as a channel icon: Waze's picture cropped to a circle as its screen draws it.
	 * Fetched from Waze's server on the picture thread the first time; the tree is read again
	 * when it has come.
	 */
	private int picture(final String url, String id) {
		if (url == null || url.isEmpty())
			return 0;
		Bitmap b;
		synchronized (pictures) {
			b = pictures.get(url);
			if (b == null) {
				if (fetching.add(url))
					fetcher.execute(new Runnable() {
						@Override
						public void run() {
							Bitmap got = fetch(url);
							boolean last;
							synchronized (pictures) {
								fetching.remove(url);
								if (got != null)
									pictures.put(url, got);
								last = fetching.isEmpty();
							}
							/* the tree read again once for the pictures that came together: when
							 * the last one has, or a moment after one while others are coming */
							final boolean now = last;
							main.post(new Runnable() {
								@Override
								public void run() {
									main.removeCallbacks(picturesCame);
									main.postDelayed(picturesCame, now ? 0 : PICTURES_BATCH_MS);
								}
							});
						}
					});
				return 0;
			}
		}
		return icons.icon(new BitmapDrawable(context.getResources(), b), "car:" + id + ":" + url.hashCode(), PICTURE_PX);
	}

	private final Runnable picturesCame = new Runnable() {
		@Override
		public void run() {
			if (!closed)
				changed.run();
		}
	};

	private static Bitmap fetch(String address) {
		HttpURLConnection c = null;
		try {
			URL u = new URL(address);
			if (!"https".equals(u.getProtocol()) && !"http".equals(u.getProtocol()))
				return null;
			c = (HttpURLConnection)u.openConnection();
			c.setConnectTimeout(10_000);
			c.setReadTimeout(15_000);
			if (c.getResponseCode() != HttpURLConnection.HTTP_OK)
				return null;
			ByteArrayOutputStream out = new ByteArrayOutputStream();
			try (InputStream in = c.getInputStream()) {
				byte[] buf = new byte[16384];
				for (int n; (n = in.read(buf)) > 0;) {
					out.write(buf, 0, n);
					if (out.size() > 4 << 20)
						return null; /* not a picture of a car icon */
				}
			}
			byte[] data = out.toByteArray();
			Bitmap src = BitmapFactory.decodeByteArray(data, 0, data.length);
			return src == null ? null : circle(src);
		} catch (java.io.IOException | RuntimeException e) {
			Log.w(TAG, "fetching a car icon's picture", e);
			return null;
		} finally {
			if (c != null)
				c.disconnect();
		}
	}

	/* the picture's centre square, scaled to the icon size, outside its circle transparent (Waze's crop and clip) */
	private static Bitmap circle(Bitmap src) {
		int side = Math.min(src.getWidth(), src.getHeight());
		Bitmap square = Bitmap.createBitmap(src, (src.getWidth() - side) / 2, (src.getHeight() - side) / 2, side, side);
		Bitmap scaled = Bitmap.createScaledBitmap(square, PICTURE_PX, PICTURE_PX, true);
		int n = PICTURE_PX;
		int[] px = new int[n * n];
		scaled.getPixels(px, 0, n, 0, 0, n, n);
		float r = n / 2f;
		for (int y = 0; y < n; y++)
			for (int x = 0; x < n; x++) {
				float dx = x + 0.5f - r, dy = y + 0.5f - r;
				float d = (float)Math.sqrt(dx * dx + dy * dy);
				/* one pixel of antialiasing at the edge */
				float cover = Math.max(0f, Math.min(1f, r - d + 0.5f));
				if (cover < 1f) {
					int p = px[y * n + x];
					int a = Math.round(((p >>> 24) & 0xff) * cover);
					px[y * n + x] = (a << 24) | (p & 0xffffff);
				}
			}
		Bitmap out = Bitmap.createBitmap(n, n, Bitmap.Config.ARGB_8888);
		out.setPixels(px, 0, n, 0, 0, n, n);
		return out;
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
