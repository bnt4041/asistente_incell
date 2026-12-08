package dev.asistente.app

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Test

class PcmFramerTest {

    private fun collect(framer: PcmFramer, data: ByteArray, length: Int = data.size): List<ByteArray> {
        val out = mutableListOf<ByteArray>()
        framer.push(data, length) { out += it }
        return out
    }

    @Test
    fun frameSizeIs100msOf16kMono16bit() {
        assertEquals(16000 * 2 / 10, PcmFramer.FRAME_BYTES)
    }

    @Test
    fun exactMultipleEmitsWholeFramesAndKeepsNothing() {
        val framer = PcmFramer(4)
        val frames = collect(framer, ByteArray(8) { it.toByte() })
        assertEquals(2, frames.size)
        assertArrayEquals(byteArrayOf(0, 1, 2, 3), frames[0])
        assertArrayEquals(byteArrayOf(4, 5, 6, 7), frames[1])
        assertEquals(0, framer.buffered)
    }

    @Test
    fun remainderCarriesOverToTheNextPush() {
        val framer = PcmFramer(4)
        assertEquals(0, collect(framer, byteArrayOf(1, 2, 3)).size)
        assertEquals(3, framer.buffered)
        val frames = collect(framer, byteArrayOf(4, 5, 6, 7, 8, 9))
        assertEquals(2, frames.size)
        assertArrayEquals(byteArrayOf(1, 2, 3, 4), frames[0])
        assertArrayEquals(byteArrayOf(5, 6, 7, 8), frames[1])
        assertEquals(1, framer.buffered)
    }

    @Test
    fun onlyTheFirstLengthBytesOfTheBufferCount() {
        val framer = PcmFramer(4)
        val frames = collect(framer, byteArrayOf(1, 2, 3, 4, 99, 99), length = 4)
        assertEquals(1, frames.size)
        assertArrayEquals(byteArrayOf(1, 2, 3, 4), frames[0])
        assertEquals(0, framer.buffered)
    }

    @Test
    fun emptyOrNegativeLengthIsIgnored() {
        val framer = PcmFramer(4)
        assertEquals(0, collect(framer, ByteArray(4), 0).size)
        assertEquals(0, collect(framer, ByteArray(4), -1).size)
        assertEquals(0, framer.buffered)
    }

    @Test
    fun framesAreIndependentCopies() {
        val framer = PcmFramer(2)
        val source = byteArrayOf(1, 2)
        val frames = collect(framer, source)
        source[0] = 9
        assertArrayEquals(byteArrayOf(1, 2), frames[0])
    }

    @Test
    fun resetDropsPending() {
        val framer = PcmFramer(4)
        collect(framer, byteArrayOf(1, 2))
        framer.reset()
        assertEquals(0, framer.buffered)
    }

    @Test
    fun defaultFramerSplitsOneSecondIntoTenFrames() {
        val frames = collect(PcmFramer(), ByteArray(32000))
        assertEquals(10, frames.size)
        assertEquals(3200, frames[0].size)
    }
}
