import 'package:file_picker/file_picker.dart';

class PickedDocument {
  const PickedDocument({required this.name, required this.bytes});

  final String name;
  final List<int> bytes;
}

/// Wraps the file_picker plugin so no other layer depends on it.
/// Extensions mirror what the backend parser can actually read.
class DocumentPicker {
  const DocumentPicker();

  static const extensions = [
    'pdf',
    'docx',
    'pptx',
    'html',
    'htm',
    'md',
    'txt',
    'png',
    'jpg',
    'jpeg',
  ];

  /// Lets the user select any number of files at once. Empty list = cancelled.
  Future<List<PickedDocument>> pickMany() async {
    final files = await FilePicker.pickFiles(
      type: FileType.custom,
      allowedExtensions: extensions,
    );
    return [
      for (final file in files)
        PickedDocument(name: file.name, bytes: await file.readAsBytes()),
    ];
  }
}
