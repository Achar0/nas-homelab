package it.achar0.desk

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.Button
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

/** Home's address and token. Opened on first run and by a two-finger hold on the display. */
@Composable
fun SettingsScreen(prefs: Prefs, onDone: () -> Unit) {
  var url by remember { mutableStateOf(prefs.url) }
  var token by remember { mutableStateOf(prefs.token) }
  var result by remember { mutableStateOf("") }
  val scope = rememberCoroutineScope()

  Column(
    Modifier.fillMaxSize().background(Color.Black).padding(40.dp),
    verticalArrangement = Arrangement.spacedBy(16.dp),
  ) {
    Text("Impostazioni", color = Color.White, fontSize = 26.sp)
    OutlinedTextField(
      url, { url = it }, label = { Text("Indirizzo di Home (https://…:3443)") }, singleLine = true,
      keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri),
    )
    OutlinedTextField(
      token, { token = it }, label = { Text("Token") }, singleLine = true,
      visualTransformation = PasswordVisualTransformation(),
    )
    Row(horizontalArrangement = Arrangement.spacedBy(16.dp)) {
      // Prova tests what is typed, without saving it: Chiudi still discards it
      Button({
        scope.launch {
          result = when (val r = withContext(Dispatchers.IO) { DeskApi(url, token).get() }) {
            is Fetch.Ok -> "Ok"
            Fetch.BadToken -> "Token sbagliato"
            is Fetch.Failed -> if (r.code == 404) "404: desk spento su Home o indirizzo sbagliato" else "Errore HTTP ${r.code}"
            Fetch.Unreachable -> "Non raggiungibile"
          }
        }
      }) { Text("Prova") }
      Button({ prefs.url = url; prefs.token = token; onDone() }) { Text("Salva") }
      TextButton(onDone) { Text("Chiudi") }
      Text(result, color = Color.White, fontSize = 18.sp, modifier = Modifier.padding(start = 8.dp).width(260.dp))
    }
  }
}
