/ One marker per booking, after the successful native batch write.
.bk.mark:{[id] .sg.put `kind`topic`site`correlation`rows!(`insert;`bookings;`booked;string id;1j)};
.bk.observed:{[offset]
 n:.bk.post offset;
 .bk.mark each offset+til 16;
 n};
