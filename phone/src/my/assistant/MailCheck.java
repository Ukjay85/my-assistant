package my.assistant;

import android.app.job.*;
import android.content.*;
import java.util.Map;
import my.assistant.logic.Json;

/** Looks for new customer emails about every 15 minutes while the phone has internet. The phone may run it later to save battery. */
public final class MailCheck extends JobService {
    private static final int ID = 2;

    static void plan(Context c) {
        JobScheduler jobs = c.getSystemService(JobScheduler.class);
        boolean planned = jobs.getPendingJob(ID) != null;
        if (!Phone.api(c).hasMail()) {
            if (planned) jobs.cancel(ID);
        } else if (!planned) {  // planning it again would start the wait over
            jobs.schedule(new JobInfo.Builder(ID, new ComponentName(c, MailCheck.class)).setPeriodic(15 * 60 * 1000)
                    .setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY).setPersisted(true).build());
        }
    }

    @Override public boolean onStartJob(JobParameters p) {
        new Thread(() -> {
            try {
                Map<String, Object> r = Phone.api(this).checkMail();
                if (r != null) Reminders.news(this, Json.list(r, "alerts"));
            } catch (RuntimeException e) {
                // the next run will try again
            } finally {
                jobFinished(p, false);
            }
        }).start();
        return true;
    }

    @Override public boolean onStopJob(JobParameters p) { return false; }
}
