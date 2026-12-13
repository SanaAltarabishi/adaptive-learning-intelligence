import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/providers.dart';
import '../domain/models.dart';

final coursesProvider = FutureProvider.autoDispose<List<Course>>(
  (ref) => ref.watch(learningRepositoryProvider).courses(),
);
