package my.assistant;

import android.app.*;
import android.content.*;
import android.media.AudioAttributes;
import android.net.Uri;
import android.os.Build;
import android.service.notification.StatusBarNotification;
import java.util.*;
import my.assistant.logic.Api;
import my.assistant.logic.Json;

/** Shows reminders, and sets one alarm for the next one. Also runs after a restart, an update, or a clock change. */
public final class Reminders extends BroadcastReceiver {
    static final String TASKS = "tasks", FINDS = "finds", MAIL = "mail";
    private static final String DONE = "my.assistant.DONE", SNOOZE = "my.assistant.SNOOZE", ALARM = "my.assistant.ALARM";

    @Override public void onReceive(Context c, Intent i) {
        String what = String.valueOf(i.getAction());
        int id = i.getIntExtra("id", 0);
        if (what.startsWith(DONE)) Phone.api(c).ask("done", Json.map("id", id));
        if (what.startsWith(SNOOZE)) Phone.api(c).ask("snooze", Json.map("id", id, "minutes", i.getIntExtra("minutes", 5)));
        if (id != 0) c.getSystemService(NotificationManager.class).cancel(TASKS, id);
        check(c);
        DailyCheck.plan(c);
        MailCheck.plan(c);
    }

    /** Show anything due, then set the next alarm. */
    static void check(Context c) {
        Api api = Phone.api(c);
        for (Map<String, Object> t : api.due()) show(c, t);
        plan(c);
    }

    static void plan(Context c) {
        Api api = Phone.api(c);
        NotificationManager shown = c.getSystemService(NotificationManager.class);
        Set<Integer> active = api.active();
        for (StatusBarNotification n : shown.getActiveNotifications())  // finished, turned off or deleted
            if (TASKS.equals(n.getTag()) && !active.contains(n.getId())) shown.cancel(TASKS, n.getId());
        AlarmManager alarms = c.getSystemService(AlarmManager.class);
        PendingIntent ring = PendingIntent.getBroadcast(c, 0, new Intent(c, Reminders.class).setAction(ALARM),
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
        long next = api.nextAlarm();
        if (next == 0) { alarms.cancel(ring); return; }
        if (Build.VERSION.SDK_INT < 31 || alarms.canScheduleExactAlarms()) alarms.setExactAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, next, ring);
        else alarms.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, next, ring);
    }

    static void channels(Context c) {
        NotificationManager m = c.getSystemService(NotificationManager.class);
        NotificationChannel tasks = new NotificationChannel(TASKS, "Reminders", NotificationManager.IMPORTANCE_HIGH);
        tasks.setSound(Uri.parse("android.resource://" + c.getPackageName() + "/raw/chime"),
                new AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_NOTIFICATION).setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION).build());
        tasks.enableVibration(true);
        m.createNotificationChannel(tasks);
        m.createNotificationChannel(new NotificationChannel(FINDS, "Daily finds and price drops", NotificationManager.IMPORTANCE_DEFAULT));
        m.createNotificationChannel(new NotificationChannel(MAIL, "New customer emails", NotificationManager.IMPORTANCE_DEFAULT));
    }

    private static PendingIntent open(Context c, String page) {
        return PendingIntent.getActivity(c, page.hashCode(), new Intent(c, Main.class).setAction("my.assistant.OPEN." + page).putExtra("page", page),
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
    }

    private static Notification.Action button(Context c, String text, String action, int id, int minutes) {
        Intent i = new Intent(c, Reminders.class).setAction(action + "." + id + "." + minutes).putExtra("id", id).putExtra("minutes", minutes);
        return new Notification.Action.Builder(null, text, PendingIntent.getBroadcast(c, 0, i, PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE)).build();
    }

    private static Notification.Builder note(Context c, String channel, String title, String text, String page) {
        channels(c);
        return new Notification.Builder(c, channel).setSmallIcon(R.drawable.bell).setColor(c.getColor(R.color.accent)).setContentTitle(title)
                .setContentText(text).setStyle(new Notification.BigTextStyle().bigText(text)).setContentIntent(open(c, page)).setAutoCancel(true)
                .setShowWhen(true);
    }

    private static void show(Context c, Map<String, Object> t) {
        int id = Json.whole(t, "id");
        c.getSystemService(NotificationManager.class).notify(TASKS, id, note(c, TASKS, Json.str(t, "name"), Json.str(t, "text"), "tasks")
                .setCategory(Notification.CATEGORY_REMINDER).addAction(button(c, "Done for today", DONE, id, 0))
                .addAction(button(c, "Snooze 5 min", SNOOZE, id, 5)).addAction(button(c, "15 min", SNOOZE, id, 15)).build());
    }

    static void news(Context c, List<Object> alerts) {
        for (Object o : alerts) {
            Map<String, Object> a = Json.obj(o);
            String text = Json.str(a, "text");
            String channel = "inbox".equals(Json.str(a, "page")) ? MAIL : FINDS;
            c.getSystemService(NotificationManager.class).notify(channel, (Json.str(a, "title") + text).hashCode(),
                    note(c, channel, Json.str(a, "title"), text, Json.str(a, "page")).build());
        }
    }
}
