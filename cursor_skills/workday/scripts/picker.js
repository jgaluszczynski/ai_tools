// Run with osascript -l JavaScript. The picker never receives the memo.
ObjC.import("AppKit");

function run() {
    const app = $.NSApplication.sharedApplication;
    if (!$.NSScreen.screens.count) return "HEADLESS";
    app.setActivationPolicy($.NSApplicationActivationPolicyAccessory);

    const calendar = $.NSCalendar.alloc.initWithCalendarIdentifier(
        $.NSCalendarIdentifierGregorian
    );
    calendar.timeZone = $.NSTimeZone.localTimeZone;
    const picker = $.NSDatePicker.alloc.initWithFrame($.NSMakeRect(0, 0, 300, 200));
    picker.datePickerStyle = $.NSClockAndCalendarDatePickerStyle;
    picker.datePickerElements = $.NSYearMonthDayDatePickerElementFlag;
    picker.calendar = calendar;
    picker.timeZone = calendar.timeZone;
    picker.dateValue = $.NSDate.date;
    picker.sizeToFit;

    const alert = $.NSAlert.alloc.init;
    alert.messageText = "Choose a local memo date";
    alert.accessoryView = picker;
    alert.addButtonWithTitle("Save");
    alert.addButtonWithTitle("Cancel").keyEquivalent = "\x1b";
    app.activateIgnoringOtherApps(true);
    if (alert.runModal !== $.NSAlertFirstButtonReturn) return "CANCELLED";

    // Extract calendar fields in the picker's zone, never a UTC timestamp.
    const fields = $.NSCalendarUnitYear | $.NSCalendarUnitMonth | $.NSCalendarUnitDay;
    const day = calendar.componentsFromDate(fields, picker.dateValue);
    return String(day.year).padStart(4, "0") + "-" +
        String(day.month).padStart(2, "0") + "-" + String(day.day).padStart(2, "0");
}
