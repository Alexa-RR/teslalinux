package org.teslalinux.waze;

import android.content.Context;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.util.Log;
import android.util.Patterns;
import java.lang.reflect.Field;
import java.lang.reflect.InvocationHandler;
import java.lang.reflect.InvocationTargetException;
import java.lang.reflect.Method;
import java.lang.reflect.Proxy;
import java.util.HashMap;
import java.util.List;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

/**
 * teslalinux: Waze's own account login (an email address, then a code Waze's server mails) run by
 * Waze's login flow in its process, for the car page (docs/UPSTREAM-NOTES.md, "The app's login").
 *
 * <p>Waze's settings start its login flow ("uid") with a model for the LOGIN flow; the flow's
 * states publish the screen to show (email or username, the code, an error, no account found) and
 * take the events Waze's screens send (the email, the code, resend, back, close). This class starts
 * the same flow, reads the published screen and the flow's queue of errors and notes, and sends the
 * same events, so Waze's server sends and checks the code and Waze keeps the session as after a
 * login on its phone screens.
 *
 * <p>The flow's first state asks Waze's screen launcher for the login activity, which the Car
 * interface has no window for: while a login runs here, the launcher Waze's states use is a stand-in
 * that keeps that one request back (it would otherwise wait and open the login activity on the
 * phone screen later) and passes every other request to Waze's own launcher, which is put back when
 * the flow ends. Branches that need Waze's phone screens (its privacy and parental consent pages,
 * Google sign-in) are reported as such and the flow is closed.
 *
 * <p>Everything here runs on the app's main thread, as Waze's flow does: the host calls it there,
 * and the flow is watched by polling on the main looper (Waze's listener type is a class). The
 * email address and the code are never logged.
 */
final class WazeLogin {
	private static final String TAG = "WazeLogin";
	private static final long POLL_MS = 150;
	/** how long the email step may take: Waze shows no progress for it */
	private static final long SEND_TIMEOUT_MS = 30_000;
	/** how long a log out may take before the login starts (switch account) */
	private static final long LOGOUT_TIMEOUT_MS = 15_000;
	/** how long the account is watched after a login: Waze logs in again natively, later */
	private static final long ACCOUNT_WATCH_MS = 10_000;

	interface Listener {
		void loginChanged();

		void accountChanged();
	}

	private final JSONObject map;
	private final ClassLoader loader;
	private final Context context;
	private final Listener listener;
	private final Handler main = new Handler(Looper.getMainLooper());
	private final HashMap<String, Class<?>> classes = new HashMap<>();
	private JSONObject methods, fields, strings;

	/* the flow as this class runs it */
	private boolean active;		/* a login started here and not ended */
	private boolean sawRunning;	/* Waze's flow reported running since the start */
	private boolean loggingOut;	/* switch account: waiting for the log out before the login */
	private long logoutUntil;
	private boolean sending;	/* the email sent, no answer yet */
	private long sendUntil;
	private int sentSerial;
	private String error, notice;	/* in Waze's words */
	private String phoneOnlyState;	/* a state that needs Waze's phone screens */
	private long watchAccountUntil;
	private String lastState;
	private boolean polling, closed;

	/* the launcher stand-in */
	private Object hubManager, realLauncher;
	private Field launcherField;
	private boolean hooked;

	WazeLogin(JSONObject map, ClassLoader loader, Context context, Listener listener) {
		this.map = map;
		this.loader = loader;
		this.context = context;
		this.listener = listener;
	}

	/** every name of the map's login section found in the installed Waze */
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
				if (owner != null && findMethod(owner, methods.getString(k), -1) == null)
					throw new NoSuchMethodException(owner.getName() + "." + methods.getString(k) + " (" + k + ")");
			}
			for (String k : new String[] {"controller.status", "controllerBase.current", "services.install", "services.privacyConsent", "services.childConsent", "hubManager.launcher"}) {
				Class<?> owner = classes.get(k.substring(0, k.indexOf('.')));
				owner.getDeclaredField(fields.getString(k));
			}
			for (java.util.Iterator<String> it = strings.keys(); it.hasNext();) {
				String k = it.next();
				if (stringId(strings.getString(k)) == 0)
					throw new NoSuchFieldException("string " + strings.getString(k));
			}
			return true;
		} catch (JSONException | ReflectiveOperationException | LinkageError e) {
			Log.w(TAG, "the login names do not fit the installed Waze", e);
			return false;
		}
	}

	/** the settings tree row that starts the login, by its id: "login", "switch" or null */
	String rowFlow(String id) {
		JSONObject rows = map.optJSONObject("rows");
		return rows == null || id == null ? null : rows.optString(id, null);
	}

	// ---- operations from the page

	boolean op(JSONObject op) throws ReflectiveOperationException, JSONException {
		String o = op.optString("op");
		switch (o) {
			case "start":
				start("switch".equals(op.optString("flow")));
				break;
			case "cancel":
				cancel();
				break;
			case "email":
				email(op.optString("email"));
				break;
			case "code":
				if (onScreen("ENTER_PIN", "ENTER_PIN_WITH_GUEST_LOGIN"))
					send(newEvent("eventCode", op.optString("code").trim()));
				break;
			case "resend":
				resend();
				break;
			case "back":
				back();
				break;
			case "action":
				action(op.optString("id"));
				break;
			case "logout":
				logout(false);
				break;
			default:
				return false;
		}
		poll();
		return true;
	}

	private void start(boolean switchAccount) throws ReflectiveOperationException {
		error = notice = phoneOnlyState = null;
		if (active && running()) {
			ensurePolling();
			return; /* attach to the login in progress */
		}
		if (!isGuest()) {
			if (!switchAccount)
				return; /* logged in already: the state says so */
			logout(true);
			return;
		}
		begin();
	}

	private void begin() throws ReflectiveOperationException {
		/* Waze's privacy and parental consent pages come first when they are due: phone screens */
		Object services = callStatic("services", "services.get");
		if (consentDue(field(services, "services", "services.privacyConsent"), true)
		    || consentDue(field(services, "services", "services.childConsent"), false)) {
			error = text("error");
			phoneOnlyState = "PrivacyConsent";
			active = false;
			changed();
			return;
		}
		hook(services);
		Object model = callStatic("modelFactory", "modelFactory.make", enumOf("flowType", "LOGIN"), enumOf("flowContext", "SETTINGS"));
		active = true;
		sawRunning = false;
		sending = false;
		call(controller(), "controller.start", model);
		dropPendingLoginActivity();
		Log.i(TAG, "Waze's login flow started");
		ensurePolling();
	}

	private boolean consentDue(Object consent, boolean privacy) throws ReflectiveOperationException {
		boolean pending = (Boolean)call(consent, "consent.pending");
		return privacy ? pending && !(Boolean)call(consent, "consent.given") : pending;
	}

	private void email(String raw) throws ReflectiveOperationException {
		if (!active || !onScreen("USERNAME", "ENTER_EMAIL"))
			return;
		/* as Waze's email field: trimmed, and only an email address (a username is Waze's password login) */
		String email = raw == null ? "" : raw.trim();
		if (!Patterns.EMAIL_ADDRESS.matcher(email).matches()) {
			error = text("wrongEmail");
			changed();
			return;
		}
		error = notice = null;
		sending = true;
		sendUntil = SystemClock.uptimeMillis() + SEND_TIMEOUT_MS;
		sentSerial = serial();
		send(newEvent("eventEmail", email, 0));
	}

	private void resend() throws ReflectiveOperationException {
		if (onScreen("ENTER_PIN", "ENTER_PIN_WITH_GUEST_LOGIN", "EMAIL_ERROR")) {
			error = notice = null;
			send(newEvent("eventResend"));
		}
	}

	private void back() throws ReflectiveOperationException {
		if (!active)
			return;
		error = notice = null;
		/* back on the first screen closes the flow (Waze closes its activity there) */
		if (onScreen("USERNAME", "ENTER_EMAIL") || screen() == null)
			cancel();
		else
			send(newEvent("eventBack"));
	}

	private void action(String id) throws ReflectiveOperationException {
		switch (id) {
			case "resend":
				resend();
				break;
			case "back":
				back();
				break;
			case "cancel":
				cancel();
				break;
			case "logout":
				logout(false);
				break;
			default:
				break;
		}
	}

	private void cancel() throws ReflectiveOperationException {
		loggingOut = false;
		sending = false;
		error = notice = phoneOnlyState = null;
		if (active && running())
			send(newEvent("eventCancel"));
		end();
	}

	/* Waze's log out (its settings' Log out after its confirmation), then the login when switching */
	private void logout(boolean thenLogin) throws ReflectiveOperationException {
		if (isGuest()) {
			if (thenLogin)
				begin();
			return;
		}
		Object nm = callStatic("nativeManager", "nativeManager.get");
		call(nm, "nativeManager.logout");
		Log.i(TAG, "Waze's log out" + (thenLogin ? ", then its login" : ""));
		loggingOut = thenLogin;
		logoutUntil = SystemClock.uptimeMillis() + LOGOUT_TIMEOUT_MS;
		watchAccountUntil = SystemClock.uptimeMillis() + ACCOUNT_WATCH_MS;
		ensurePolling();
	}

	// ---- the flow's state for the page

	JSONObject state() {
		try {
			JSONObject s = new JSONObject();
			boolean guest = isGuest();
			s.put("active", active || loggingOut);
			s.put("loggedIn", !guest);
			JSONObject account = account();
			if (!guest && account != null)
				s.put("account", account);
			JSONArray actions = new JSONArray();
			if (loggingOut) {
				s.put("screen", "LOGGING_OUT").put("loading", true).put("message", text("loading"));
			} else if (phoneOnlyState != null) {
				s.put("screen", phoneOnlyState).put("phoneOnly", true);
			} else if (active) {
				Object ui = ui();
				String screen = screen();
				String dialog = ui == null ? null : name(call(ui, "uiState.dialog"));
				Object st = call(controller(), "controllerBase.state");
				boolean loading = sending || call(st, "controllerState.loader") != null;
				String email = emailAddress();
				s.put("loading", loading);
				if (map.optString("dialogAccountNotFound").equals(dialog))
					screen = "LOGIN_ACCOUNT_NOT_FOUND";
				if (screen != null)
					s.put("screen", screen);
				if (email != null && !email.isEmpty())
					s.put("email", email);
				if ("ENTER_PIN".equals(screen) || "ENTER_PIN_WITH_GUEST_LOGIN".equals(screen)) {
					int n = codeLength();
					/* Waze's code screen shows 4 digits until its server has said how many */
					s.put("codeLength", n > 0 ? n : 4);
					s.put("title", text("codeTitle")).put("message", text("codeMessage", email));
					actions.put(action("resend", text("codeResend"), false));
				} else if ("EMAIL_ERROR".equals(screen)) {
					s.put("title", text("codeErrorTitle", email)).put("message", text("codeErrorMessage"));
					actions.put(action("resend", text("codeErrorResend"), true));
					actions.put(action("back", text("notFoundRetry"), false));
				} else if ("LOGIN_ACCOUNT_NOT_FOUND".equals(screen)) {
					s.put("title", text(dialog != null ? "notFoundDialogTitle" : "notFoundTitle"));
					actions.put(action("back", text("notFoundRetry"), true));
				}
			}
			if (!guest && !active && !loggingOut)
				actions.put(action("logout", text("logOut"), false));
			if (actions.length() > 0)
				s.put("actions", actions);
			if (error != null)
				s.put("error", error);
			if (notice != null)
				s.put("notice", notice);
			return s;
		} catch (ReflectiveOperationException | JSONException | RuntimeException e) {
			Log.w(TAG, "reading Waze's login flow", e);
			return null;
		}
	}

	private static JSONObject action(String id, String title, boolean primary) throws JSONException {
		return new JSONObject().put("id", id).put("title", title).put("primary", primary);
	}

	private JSONObject account() throws ReflectiveOperationException, JSONException {
		Object p = callStatic("profiles", "profiles.current");
		if (p == null)
			return null;
		JSONObject a = new JSONObject();
		Object basic = p.getClass().getMethod("getBasicInfo").invoke(p);
		String name = null, email = null;
		if (basic != null) {
			email = (String)basic.getClass().getMethod("getEmail").invoke(basic);
			String first = (String)basic.getClass().getMethod("getFirstName").invoke(basic);
			String last = (String)basic.getClass().getMethod("getLastName").invoke(basic);
			String full = ((first == null ? "" : first) + " " + (last == null ? "" : last)).trim();
			if (!full.isEmpty())
				name = full;
		}
		if (name == null) {
			Object user = p.getClass().getMethod("getUserName").invoke(p);
			if (user instanceof String && !((String)user).isEmpty())
				name = (String)user;
		}
		if (name != null)
			a.put("name", name);
		if (email != null && !email.isEmpty())
			a.put("email", email);
		return a;
	}

	// ---- watching the flow

	private void ensurePolling() {
		if (polling || closed)
			return;
		polling = true;
		main.postDelayed(pollTask, POLL_MS);
	}

	private final Runnable pollTask = new Runnable() {
		@Override
		public void run() {
			polling = false;
			if (closed)
				return;
			poll();
			if (active || loggingOut || SystemClock.uptimeMillis() < watchAccountUntil)
				ensurePolling();
		}
	};

	/* one look at the flow: its queue of errors and notes, its end, and a state the page must see */
	private void poll() {
		try {
			long now = SystemClock.uptimeMillis();
			if (loggingOut) {
				if (isGuest()) {
					loggingOut = false;
					begin();
				} else if (now > logoutUntil) {
					loggingOut = false;
					error = text("networkError");
				}
			}
			if (active) {
				drainEvents();
				boolean running = running();
				if (running)
					sawRunning = true;
				String current = currentStateName();
				if (current != null && phoneOnly(current)) {
					/* a branch that needs Waze's phone screens: closed, and said so */
					Log.i(TAG, "Waze's login needs its phone screens here (" + current + ")");
					phoneOnlyState = current;
					send(newEvent("eventCancel"));
					end();
				} else if (sawRunning && !running) {
					Log.i(TAG, "Waze's login flow ended: " + name(call(statusValue(), "status.exit")));
					end();
				} else if (sending && (serial() != sentSerial || error != null || !onScreen("USERNAME", "ENTER_EMAIL"))) {
					sending = false;
				} else if (sending && now > sendUntil) {
					sending = false;
					error = text("networkError");
				}
			}
		} catch (ReflectiveOperationException | RuntimeException e) {
			Log.w(TAG, "watching Waze's login flow", e);
		}
		changed();
	}

	/* the flow's queue: errors and notes as Waze's screens show them, the rest is theirs to act on */
	private void drainEvents() throws ReflectiveOperationException {
		Object c = controller();
		for (int i = 0; i < 32; i++) {
			Object ev = call(c, "controllerBase.nextEvent");
			if (ev == null)
				return;
			if (is(ev, "outError")) {
				error = errorText(call(ev, "outError.error"));
				sending = false;
			} else if (is(ev, "outToast")) {
				notice = textOf((Integer)call(ev, "outToast.text"));
			} else if (is(ev, "outNote")) {
				notice = textOf((Integer)call(ev, "outNote.text"));
			}
		}
	}

	/* an error result as Waze shows it: the server's title and text when it gave them, else its own */
	private String errorText(Object err) {
		try {
			if (err != null) {
				Method server = findMethod(err.getClass(), "hasServerError", 0);
				if (server != null && (Boolean)server.invoke(err)) {
					String title = stringField(err, "title"), body = stringField(err, "body");
					String t = title == null ? body : body == null ? title : title + "\n" + body;
					if (t != null && !t.trim().isEmpty())
						return t.trim();
				}
			}
		} catch (ReflectiveOperationException | RuntimeException e) {
			Log.w(TAG, "reading Waze's login error", e);
		}
		return text("error");
	}

	private static String stringField(Object o, String name) {
		try {
			Field f = o.getClass().getField(name);
			Object v = f.get(o);
			return v instanceof String && !((String)v).isEmpty() ? (String)v : null;
		} catch (ReflectiveOperationException e) {
			return null;
		}
	}

	private String lastSent;

	private void changed() {
		JSONObject s = state();
		String now = s == null ? null : s.toString();
		boolean accountChanged = false;
		if (s != null && lastState != null) {
			try {
				accountChanged = new JSONObject(lastState).optBoolean("loggedIn") != s.optBoolean("loggedIn");
			} catch (JSONException e) {
				accountChanged = true;
			}
		}
		if (now != null && !now.equals(lastSent)) {
			lastSent = now;
			listener.loginChanged();
		}
		lastState = now;
		if (accountChanged)
			listener.accountChanged();
	}

	private void end() {
		active = false;
		sending = false;
		unhook();
		watchAccountUntil = SystemClock.uptimeMillis() + ACCOUNT_WATCH_MS;
		ensurePolling();
	}

	/** the provider goes away: a login in progress is closed as Waze's close would */
	void close() {
		try {
			if (active && running())
				send(newEvent("eventCancel"));
		} catch (ReflectiveOperationException | RuntimeException e) {
			Log.w(TAG, "closing Waze's login flow", e);
		}
		active = false;
		loggingOut = false;
		unhook();
		closed = true;
		main.removeCallbacks(pollTask);
	}

	// ---- the launcher stand-in

	private void hook(Object services) throws ReflectiveOperationException {
		if (hooked)
			return;
		Object install = field(services, "services", "services.install");
		hubManager = call(install, "install.hubManager");
		launcherField = classes.get("hubManager").getDeclaredField(fields.optString("hubManager.launcher"));
		launcherField.setAccessible(true);
		realLauncher = launcherField.get(hubManager);
		final Object real = realLauncher;
		final String add = methods.optString("launcher.add");
		final String loginEntry = map.optString("loginActivityEntry");
		Object standIn = Proxy.newProxyInstance(classes.get("launcher").getClassLoader(), new Class<?>[] {classes.get("launcher")}, new InvocationHandler() {
			@Override
			public Object invoke(Object proxy, Method m, Object[] args) throws Throwable {
				if (m.getName().equals(add) && args != null && args.length == 1 && active && loginEntry.equals(entryName(args[0]))) {
					Log.i(TAG, "Waze's login activity kept back: the car page shows the login");
					return null;
				}
				try {
					return m.invoke(real, args);
				} catch (InvocationTargetException e) {
					throw e.getCause();
				}
			}
		});
		try {
			launcherField.set(hubManager, standIn);
			hooked = true;
		} catch (IllegalAccessException e) {
			/* the field cannot be replaced: the request is taken back right after the start instead */
			Log.w(TAG, "Waze's launcher cannot be replaced; its login activity request is removed after the start", e);
		}
	}

	private void unhook() {
		if (!hooked)
			return;
		try {
			launcherField.set(hubManager, realLauncher);
		} catch (IllegalAccessException e) {
			Log.w(TAG, "putting back Waze's launcher", e);
		}
		hooked = false;
	}

	/* without the stand-in: the login activity request taken back out of the launcher's list */
	private void dropPendingLoginActivity() throws ReflectiveOperationException {
		if (hooked || hubManager == null)
			return;
		Object flow = call(realLauncher, "launcher.entries");
		Object value = flow == null ? null : findMethod(flow.getClass(), methods.optString("stateFlow.value"), 0).invoke(flow);
		if (!(value instanceof List))
			return;
		for (Object entry : new java.util.ArrayList<Object>((List<?>)value))
			if (map.optString("loginActivityEntry").equals(entryName(entry)))
				call(realLauncher, "launcher.remove", call(entry, "launcherEntry.id"));
	}

	private String entryName(Object entry) {
		try {
			return is(entry, "launcherEntry") ? (String)call(entry, "launcherEntry.name") : null;
		} catch (ReflectiveOperationException | RuntimeException e) {
			return null;
		}
	}

	// ---- reading Waze's flow

	private Object controller() throws ReflectiveOperationException {
		return callStatic("controller", "controller.instance");
	}

	private Object statusValue() throws ReflectiveOperationException {
		Field f = classes.get("controller").getField(fields.optString("controller.status"));
		Object flow = f.get(null);
		return findMethod(flow.getClass(), methods.optString("stateFlow.value"), 0).invoke(flow);
	}

	private boolean running() throws ReflectiveOperationException {
		return (Boolean)call(statusValue(), "status.running");
	}

	private Object ui() throws ReflectiveOperationException {
		Object st = call(controller(), "controllerBase.state");
		return st == null ? null : call(st, "controllerState.ui");
	}

	private int serial() throws ReflectiveOperationException {
		Object st = call(controller(), "controllerBase.state");
		return st == null ? 0 : (Integer)call(st, "controllerState.serial");
	}

	/* the screen Waze's flow shows, by its own name (USERNAME, ENTER_PIN_WITH_GUEST_LOGIN, ...) */
	private String screen() throws ReflectiveOperationException {
		Object ui = ui();
		return ui == null ? null : name(call(ui, "uiState.screen"));
	}

	private boolean onScreen(String... names) throws ReflectiveOperationException {
		String s = screen();
		for (String n : names)
			if (n.equals(s))
				return true;
		return false;
	}

	/* the flow's current state by its name (Waze's states are named: "PinCodeEnterState", ...) */
	private String currentStateName() throws ReflectiveOperationException {
		Field f = classes.get("controllerBase").getDeclaredField(fields.optString("controllerBase.current"));
		f.setAccessible(true);
		Object st = f.get(controller());
		return st == null ? null : st.toString();
	}

	private boolean phoneOnly(String state) {
		JSONArray a = map.optJSONArray("phoneOnlyStates");
		if (a != null)
			for (int i = 0; i < a.length(); i++)
				if (state.equals(a.optString(i)))
					return true;
		return false;
	}

	private Object emailParameters() throws ReflectiveOperationException {
		Object model = call(controller(), "controllerBase.model");
		return model == null ? null : model.getClass().getMethod("getEmailParameters").invoke(model);
	}

	private String emailAddress() throws ReflectiveOperationException {
		Object p = emailParameters();
		return p == null ? null : (String)p.getClass().getMethod("getEmailAddress").invoke(p);
	}

	private int codeLength() throws ReflectiveOperationException {
		Object p = emailParameters();
		return p == null ? 0 : ((Number)p.getClass().getMethod("getPinCodeLength").invoke(p)).intValue();
	}

	private boolean isGuest() throws ReflectiveOperationException {
		Object mw = callStatic("myWaze", "myWaze.get");
		return (Boolean)call(mw, "myWaze.isGuest");
	}

	private void send(Object event) throws ReflectiveOperationException {
		call(controller(), "controller.send", event);
	}

	private Object newEvent(String role, Object... args) throws ReflectiveOperationException {
		Class<?> c = classes.get(role);
		for (java.lang.reflect.Constructor<?> k : c.getDeclaredConstructors())
			if (k.getParameterTypes().length == args.length) {
				k.setAccessible(true);
				return k.newInstance(args);
			}
		throw new NoSuchMethodException(c.getName() + " with " + args.length + " arguments");
	}

	// ---- Waze's words

	private int stringId(String name) {
		return context.getResources().getIdentifier(name, "string", context.getPackageName());
	}

	/* a string of the map by its key, in Waze's language (Waze's own string provider) */
	private String text(String key, Object... args) {
		int id = stringId(strings.optString(key));
		return id == 0 ? null : textOf(id, args);
	}

	private String textOf(int id, Object... args) {
		try {
			Object provider = callStatic("strings", "strings.get");
			Method m = findMethod(provider.getClass(), methods.optString("provider.text"), 2);
			Object[] a = args == null ? new Object[0] : args;
			for (int i = 0; i < a.length; i++)
				if (a[i] == null)
					a[i] = "";
			return (String)m.invoke(provider, id, a);
		} catch (ReflectiveOperationException | RuntimeException e) {
			return context.getString(id);
		}
	}

	// ---- reflection by the map's names

	private boolean is(Object o, String role) {
		Class<?> c = classes.get(role);
		return c != null && c.isInstance(o);
	}

	private Object enumOf(String role, String name) {
		for (Object e : classes.get(role).getEnumConstants())
			if (((Enum<?>)e).name().equals(name))
				return e;
		throw new IllegalArgumentException(role + " " + name);
	}

	private static String name(Object e) {
		return e instanceof Enum ? ((Enum<?>)e).name() : null;
	}

	private Object field(Object target, String role, String key) throws ReflectiveOperationException {
		Field f = classes.get(role).getDeclaredField(fields.optString(key));
		f.setAccessible(true);
		return f.get(target);
	}

	private Object callStatic(String role, String key, Object... args) throws ReflectiveOperationException {
		Method m = findMethod(classes.get(role), methods.optString(key), args.length);
		if (m == null)
			throw new NoSuchMethodException(key);
		try {
			return m.invoke(null, args);
		} catch (InvocationTargetException e) {
			throw unwrap(e);
		}
	}

	private Object call(Object target, String key, Object... args) throws ReflectiveOperationException {
		Method m = findMethod(target.getClass(), methods.optString(key), args.length);
		if (m == null)
			throw new NoSuchMethodException(target.getClass().getName() + "." + methods.optString(key) + " (" + key + ")");
		try {
			return m.invoke(target, args);
		} catch (InvocationTargetException e) {
			throw unwrap(e);
		}
	}

	private static RuntimeException unwrap(InvocationTargetException e) {
		Throwable t = e.getCause();
		return t instanceof RuntimeException ? (RuntimeException)t : new RuntimeException(t);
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
