package my.assistant;

import android.app.job.*;
import android.content.*;
import java.util.Map;
import my.assistant.logic.Json;

/** Runs the daily searches and price checks once a day, when the phone has internet. */
public final class DailyCheck extends JobService {
    private static volatile boolean running;

    static void plan(Context c) {
        if (running) return;  // setting it again would stop the check that is going on; it plans the next one itself
        long wait = Math.max(0, Phone.api(c).nextDaily() - System.currentTimeMillis());
        c.getSystemService(JobScheduler.class).schedule(new JobInfo.Builder(1, new ComponentName(c, DailyCheck.class)).setMinimumLatency(wait)
                .setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY).setBackoffCriteria(30 * 60 * 1000, JobInfo.BACKOFF_POLICY_LINEAR).setPersisted(true).build());
    }

    @Override public boolean onStartJob(JobParameters p) {
        running = true;
        new Thread(() -> {
            boolean again = false;
            try {
                if (Phone.api(this).dailyDue()) {
                    Map<String, Object> r = Phone.api(this).daily();
                    if (r != null) {
                        again = Json.yes(r, "offline", false);
                        Reminders.news(this, Json.list(r, "alerts"));
                    }
                }
            } catch (RuntimeException e) {
                again = true;
            } finally {
                running = false;
                jobFinished(p, again);
                if (!again) plan(this);
            }
        }).start();
        return true;
    }

    @Override public boolean onStopJob(JobParameters p) { return true; }
}
