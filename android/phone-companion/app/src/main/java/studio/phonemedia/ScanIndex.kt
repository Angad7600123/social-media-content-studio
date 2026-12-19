package studio.phonemedia

import android.content.Context
import android.database.sqlite.SQLiteDatabase
import android.database.sqlite.SQLiteOpenHelper

data class ScanStamp(val id: Long, val modified: Long, val generation: Long, val size: Long)

class ScanIndex(context: Context) : SQLiteOpenHelper(context, "camera-scan.sqlite", null, 1) {
    override fun onCreate(db: SQLiteDatabase) {
        db.execSQL("CREATE TABLE metadata (name TEXT PRIMARY KEY, value TEXT NOT NULL)")
        db.execSQL("CREATE TABLE processed (id INTEGER PRIMARY KEY, modified INTEGER NOT NULL, generation INTEGER NOT NULL, size INTEGER NOT NULL)")
    }

    override fun onUpgrade(db: SQLiteDatabase, oldVersion: Int, newVersion: Int) {
        throw IllegalStateException("Unsupported scan index upgrade")
    }

    fun snapshot(version: String): Map<Long, ScanStamp> {
        val db = writableDatabase
        db.beginTransaction()
        try {
            val previous = db.rawQuery("SELECT value FROM metadata WHERE name='version'", null).use {
                if (it.moveToFirst()) it.getString(0) else null
            }
            if (previous != version) {
                db.delete("processed", null, null)
                db.execSQL("INSERT OR REPLACE INTO metadata(name,value) VALUES('version',?)", arrayOf(version))
            }
            val result = mutableMapOf<Long, ScanStamp>()
            db.rawQuery("SELECT id,modified,generation,size FROM processed", null).use {
                while (it.moveToNext()) {
                    val stamp = ScanStamp(it.getLong(0), it.getLong(1), it.getLong(2), it.getLong(3))
                    result[stamp.id] = stamp
                }
            }
            db.setTransactionSuccessful()
            return result
        } finally { db.endTransaction() }
    }

    fun mark(version: String, stamps: List<ScanStamp>) {
        val db = writableDatabase
        db.beginTransaction()
        try {
            val current = db.rawQuery("SELECT value FROM metadata WHERE name='version'", null).use {
                if (it.moveToFirst()) it.getString(0) else null
            }
            check(current == version)
            for (item in stamps) {
                val previous = db.rawQuery("SELECT modified,generation FROM processed WHERE id=?", arrayOf(item.id.toString())).use {
                    if (it.moveToFirst()) Pair(it.getLong(0), it.getLong(1)) else null
                }
                if (previous == null || item.generation > previous.second ||
                    (item.generation == previous.second && item.modified >= previous.first)) {
                    db.execSQL("INSERT OR REPLACE INTO processed(id,modified,generation,size) VALUES(?,?,?,?)",
                        arrayOf(item.id, item.modified, item.generation, item.size))
                }
            }
            db.setTransactionSuccessful()
        } finally { db.endTransaction() }
    }

    fun unmark(ids: Collection<Long>) {
        if (ids.isEmpty()) return
        val db = writableDatabase
        db.beginTransaction()
        try {
            for (id in ids) db.delete("processed", "id=?", arrayOf(id.toString()))
            db.setTransactionSuccessful()
        } finally { db.endTransaction() }
    }
}
