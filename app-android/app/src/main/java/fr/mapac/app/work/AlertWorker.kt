package fr.mapac.app.work

import android.Manifest
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.ContextCompat
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.NetworkType
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import fr.mapac.app.R
import fr.mapac.app.net.ApiClient
import fr.mapac.app.net.ApiError
import fr.mapac.app.net.Credentials
import fr.mapac.app.store.KeystoreVault
import fr.mapac.app.store.Vault
import fr.mapac.app.ui.MainActivity
import java.util.concurrent.TimeUnit

/** Toutes les 15 min (minimum WorkManager) : nouvelles alertes du serveur -> notifications. */
class AlertWorker(ctx: Context, params: WorkerParameters) : CoroutineWorker(ctx, params) {
    override suspend fun doWork(): Result {
        val vault = KeystoreVault(applicationContext)
        val url = vault.get(Vault.URL) ?: return Result.success()
        if (vault.get(Vault.TOKEN) == null) return Result.success()
        val api = ApiClient({ Credentials(url, vault.get(Vault.DEVICE_ID), vault.get(Vault.DEVICE_SECRET), vault.get(Vault.TOKEN)) })
        val last = vault.get(Vault.LAST_ALERT)?.toLongOrNull()
        return try {
            val alerts = api.alerts(last ?: 0)
            if (alerts.isNotEmpty()) {
                vault.put(Vault.LAST_ALERT, alerts.maxOf { it.id }.toString())
                if (last != null) alerts.sortedBy { it.id }.forEach { notify(applicationContext, it.id.toInt(), it.message, it.level == "alerte") }
            } else if (last == null) vault.put(Vault.LAST_ALERT, "0")
            Result.success()
        } catch (e: ApiError) {
            if (e.sessionExpired || e.code == -1) Result.success() else Result.retry()
        } catch (e: Exception) {
            Result.success()
        }
    }

    companion object {
        private const val CHANNEL = "alertes"
        private const val NAME = "mapac-alertes"

        fun schedule(ctx: Context) = runCatching {
            val req = PeriodicWorkRequestBuilder<AlertWorker>(15, TimeUnit.MINUTES)
                .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build()).build()
            WorkManager.getInstance(ctx).enqueueUniquePeriodicWork(NAME, ExistingPeriodicWorkPolicy.KEEP, req)
        }.let { }

        fun cancel(ctx: Context) { runCatching { WorkManager.getInstance(ctx).cancelUniqueWork(NAME) } }

        fun notify(ctx: Context, id: Int, text: String, important: Boolean) {
            val nm = ctx.getSystemService(NotificationManager::class.java)
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                nm.createNotificationChannel(NotificationChannel(CHANNEL, ctx.getString(R.string.channel_alerts), NotificationManager.IMPORTANCE_HIGH))
            }
            if (Build.VERSION.SDK_INT >= 33 &&
                ContextCompat.checkSelfPermission(ctx, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) return
            val pi = PendingIntent.getActivity(ctx, 0, Intent(ctx, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE)
            val n = NotificationCompat.Builder(ctx, CHANNEL).setSmallIcon(R.drawable.ic_stat_alert)
                .setContentTitle(if (important) "Ma PAC – alerte" else "Ma PAC").setContentText(text)
                .setStyle(NotificationCompat.BigTextStyle().bigText(text)).setContentIntent(pi).setAutoCancel(true)
                .setPriority(if (important) NotificationCompat.PRIORITY_HIGH else NotificationCompat.PRIORITY_DEFAULT).build()
            try { NotificationManagerCompat.from(ctx).notify(id, n) } catch (_: SecurityException) { }
        }
    }
}
