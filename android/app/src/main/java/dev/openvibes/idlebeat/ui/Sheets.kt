package dev.openvibes.idlebeat.ui

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import dev.openvibes.idlebeat.AppModel
import dev.openvibes.idlebeat.Sheet

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun Sheets(model: AppModel) {
    val sheet = model.sheet ?: return
    ModalBottomSheet(
        onDismissRequest = { model.sheet = null },
        sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true),
        containerColor = C.panel,
        contentColor = C.text,
    ) {
        key(sheet) {
            when (sheet) {
                is Sheet.AddServer -> AddServer(model, sheet)
                is Sheet.NewSession -> NewSession(model, sheet)
                is Sheet.CarryOn -> CarryOn(model, sheet)
                is Sheet.SwitchModel -> SwitchModel(model, sheet)
                is Sheet.Compact -> Compact(model, sheet)
                is Sheet.EditAgent -> EditAgent(model, sheet)
                is Sheet.Member -> Member(model, sheet)
                is Sheet.Juice -> JuiceSheet(model, sheet)
            }
        }
    }
}

/** A sheet's frame: what it is for, its fields (which scroll), and its button, always in reach. */
@Composable
fun SheetFrame(
    title: String, text: String, task: Task, action: String, go: () -> Unit, enabled: Boolean = true,
    below: @Composable () -> Unit = {}, content: @Composable ColumnScope.() -> Unit,
) {
    Column(Modifier.fillMaxWidth().imePadding().navigationBarsPadding().padding(bottom = 16.dp)) {
        Column(Modifier.weight(1f, fill = false).verticalScroll(rememberScrollState()).padding(horizontal = 20.dp)) {
            Text(title, fontWeight = FontWeight.Bold, fontSize = 22.sp)
            if (text.isNotEmpty()) Text(text, color = C.muted, fontSize = 14.sp, modifier = Modifier.padding(top = 4.dp, bottom = 4.dp))
            content()
        }
        Column(Modifier.padding(horizontal = 20.dp)) {
            task.error?.let { Text(it, color = C.danger, fontSize = 14.sp, modifier = Modifier.padding(top = 12.dp)) }
            if (action.isNotEmpty()) Primary(action, task.busy, enabled, go)
            below()
        }
    }
}

@Composable
fun Label(text: String, hint: String = "") {
    Row(Modifier.padding(top = 16.dp, bottom = 6.dp)) {
        Text(text, fontWeight = FontWeight.SemiBold, fontSize = 14.sp)
        if (hint.isNotEmpty()) Text("  $hint", color = C.faint, fontSize = 13.sp)
    }
}

/** A text field with its name above it. */
@Composable
fun Entry(label: String, hint: String, value: String, placeholder: String = "", lines: Int = 1, mono: Boolean = false, change: (String) -> Unit) {
    Label(label, hint)
    OutlinedTextField(
        value, change, singleLine = lines == 1, modifier = Modifier.fillMaxWidth().heightIn(min = if (lines > 1) (30 * lines).dp else 0.dp),
        placeholder = { if (placeholder.isNotEmpty()) Text(placeholder, color = C.faint, fontSize = if (mono) 14.sp else 16.sp, fontFamily = if (mono) Mono else null) },
        textStyle = if (mono) androidx.compose.ui.text.TextStyle(fontFamily = Mono, fontSize = 14.sp, color = C.text) else androidx.compose.material3.LocalTextStyle.current,
        colors = field(), shape = RoundedCornerShape(12.dp),
    )
}

@Composable
private fun Primary(text: String, busy: Boolean, enabled: Boolean, onClick: () -> Unit) {
    Button(
        onClick = onClick, enabled = enabled && !busy,
        modifier = Modifier.fillMaxWidth().padding(top = 16.dp).heightIn(min = 52.dp),
        shape = RoundedCornerShape(12.dp),
        colors = ButtonDefaults.buttonColors(containerColor = C.accent, contentColor = C.accentInk,
            disabledContainerColor = C.accent.copy(alpha = .35f), disabledContentColor = C.accentInk),
    ) { Text(if (busy) "Working…" else text, fontWeight = FontWeight.SemiBold, fontSize = 16.sp) }
}

@Composable
private fun AddServer(model: AppModel, sheet: Sheet.AddServer) {
    val p = sheet.pairing
    val e = sheet.edit
    var name by remember { mutableStateOf(p?.name ?: e?.name.orEmpty()) }
    var address by remember { mutableStateOf(p?.server ?: e?.url.orEmpty()) }
    var key by remember { mutableStateOf(p?.key.orEmpty()) }
    val task = rememberTask()
    SheetFrame(
        if (e != null) "Edit server" else "Add a server",
        if (p != null) "From a pairing link. Check the address, then save." else
            "A machine running the Idlebeat service. Its installer printed the address and an account key.",
        task, if (e != null) "Save" else "Connect",
        go = { task.run { model.addServer(name, address, key, e)?.let { error(it) } ; model.sheet = null } },
        below = {
            if (e != null) TextButton(onClick = { model.sheet = null; model.removeServer(e.id) }, modifier = Modifier.fillMaxWidth().padding(top = 6.dp)) {
                Text("Remove this server", color = C.danger)
            }
        },
    ) {
    Label("Address", "its Tailscale IP")
    OutlinedTextField(address, { address = it; task.error = null }, singleLine = true, modifier = Modifier.fillMaxWidth(),
        placeholder = { Text(if (model.anyHost) "100.101.102.103 or 10.0.2.2:8841" else "100.101.102.103") },
        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri, imeAction = ImeAction.Next), colors = field(),
        shape = RoundedCornerShape(12.dp))
    Label("Name", "optional")
    OutlinedTextField(name, { name = it }, singleLine = true, modifier = Modifier.fillMaxWidth(),
        placeholder = { Text("Uses the server's host name") }, colors = field(), shape = RoundedCornerShape(12.dp))
    Label("Account key", if (e != null) "leave empty to keep the saved one" else "")
    OutlinedTextField(key, { key = it; task.error = null }, singleLine = true, modifier = Modifier.fillMaxWidth(),
        visualTransformation = PasswordVisualTransformation(), colors = field(), shape = RoundedCornerShape(12.dp),
        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password, imeAction = ImeAction.Done))
    Text("Saved encrypted on this phone. Operator keys can open chats and start sessions; viewer keys only see the list.",
        color = C.faint, fontSize = 12.5.sp, modifier = Modifier.padding(top = 8.dp))
    }
}
