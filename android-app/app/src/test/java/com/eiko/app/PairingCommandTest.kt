package com.eiko.app

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * اختبارات الميزة 1 — أمر الإقران الكامل (منطق نقي بلا أندرويد):
 * القالب ثابت، الرمز وحده يُدمج فيه، والأمر يشمل التثبيت و .env و --connect.
 */
class PairingCommandTest {

    @Test fun commandContainsTheTokenVerbatim() {
        val token = "a".repeat(64)
        val cmd = PairingCommand.build(token)
        assertTrue("الرمز يجب أن يظهر حرفياً في الأمر", cmd.contains(token))
    }

    @Test fun commandInstallsPythonWritesEnvThenConnects() {
        val cmd = PairingCommand.build("0".repeat(64))
        // الترتيب: تثبيت بايثون ثم cd ثم كتابة .env ثم --connect
        val pkg = cmd.indexOf("pkg install -y python")
        val cd = cmd.indexOf("cd ~/phone-ai-agent/termux")
        val env = cmd.indexOf("echo \"EIKO_TOKEN=")
        val connect = cmd.indexOf("python eiko.py --connect")
        assertTrue(pkg == 0)
        assertTrue(cd > pkg)
        assertTrue(env > cd)
        assertTrue(connect > env)
    }

    @Test fun envWriteHidesTheTokenInDotEnvFile() {
        val cmd = PairingCommand.build("deadbeef")
        assertTrue("الكتابة في .env بأسلوب الصدى الآمن", cmd.contains("echo \"EIKO_TOKEN=deadbeef\" > .env"))
    }

    @Test fun commandIsOneShellLineWithNoNewlines() {
        val cmd = PairingCommand.build("x".repeat(64))
        assertFalse(cmd.contains("\n"))
        assertFalse(cmd.contains("\r"))
    }

    @Test fun templateIsStableNoAccidentalRenames() {
        // حماية من التراجع: المسار والمفتاح ثابتان كما توثق مواصفة الميزة
        assertTrue(PairingCommand.TEMPLATE.contains("cd ~/phone-ai-agent/termux"))
        assertTrue(PairingCommand.TEMPLATE.contains("EIKO_TOKEN=%s"))
        assertEquals(1, PairingCommand.TEMPLATE.count { it == '%' })
    }
}
